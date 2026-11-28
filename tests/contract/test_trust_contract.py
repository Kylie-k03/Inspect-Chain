"""Contract tests for the trust service. The SAME tests run against stub.py and impl.py.

impl.py is skipped until it exists. Implementations expose test hooks:
  contract_reset(), contract_open_batch(batch_id), contract_lock_batch(batch_id)
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re

import pytest
from pydantic import ValidationError

from backend.app.core.errors import DomainError
from backend.app.schemas.bundle import Bundle, Signature, VerifyResult
from backend.app.schemas.common import GENESIS_HASH
from tests.fixtures import draft, drafts

HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _impl(kind: str):
    name = f"backend.app.services.trust.{kind}"
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            pytest.skip(f"{name} not shipped yet")
        raise


@pytest.fixture(params=["stub", "impl"])
def trust(request):
    mod = _impl(request.param)
    mod.contract_reset()
    mod.contract_open_batch("B-014")
    yield mod
    mod.contract_reset()


def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _chain(n: int) -> list[dict]:
    """Build a valid chain by hand, from the contract rules alone."""
    tip, out = GENESIS_HASH, []
    for i, d in enumerate(drafts(n)):
        rec = dict(d, timestamp=f"2026-11-26T09:14:{i:02d}.000Z", prev_record_hash=tip)
        out.append(rec)
        tip = hashlib.sha256(_canonical(rec)).hexdigest()
    return out


# ---- append_record ----------------------------------------------------------------------

def test_append_returns_sha256_hex(trust):
    h = trust.append_record("B-014", draft(), "idem-0001")
    assert HEX64.fullmatch(h)


def test_append_is_idempotent_on_key(trust):
    h1 = trust.append_record("B-014", draft(), "idem-0001")
    h2 = trust.append_record("B-014", draft(), "idem-0001")
    assert h1 == h2


def test_same_key_different_record_is_duplicate_request(trust):
    trust.append_record("B-014", draft(), "idem-0001")
    with pytest.raises(DomainError) as e:
        trust.append_record("B-014", draft(detector_score="0.400000"), "idem-0001")
    assert e.value.code.value == "DUPLICATE_REQUEST"


def test_successive_appends_give_different_hashes(trust):
    hashes = {trust.append_record("B-014", d, f"idem-{i:04d}") for i, d in enumerate(drafts(5))}
    assert len(hashes) == 5


def test_float_score_is_refused(trust):
    with pytest.raises((ValidationError, DomainError)):
        trust.append_record("B-014", draft(detector_score=0.3125), "idem-0002")


def test_locked_batch_refuses_appends(trust):
    trust.contract_lock_batch("B-014")
    with pytest.raises(DomainError) as e:
        trust.append_record("B-014", draft(), "idem-0003")
    assert e.value.code.value == "BATCH_LOCKED"


# ---- verify_chain -----------------------------------------------------------------------

def test_verify_accepts_hand_built_chain(trust):
    res = trust.verify_chain(_chain(4))
    assert isinstance(res, VerifyResult) and res.ok
    assert HEX64.fullmatch(res.tip)


def test_verify_accepts_empty_chain(trust):
    res = trust.verify_chain([])
    assert res.ok and res.tip == GENESIS_HASH


def test_editing_a_record_fails_at_that_record(trust):
    recs = _chain(4)
    recs[1]["detector_score"] = "0.999999"
    res = trust.verify_chain(recs)
    assert not res.ok and res.failed_check == "chain" and res.failed_index == 1


def test_wrong_genesis_fails_at_zero(trust):
    recs = _chain(2)
    recs[0]["prev_record_hash"] = "f" * 64
    res = trust.verify_chain(recs)
    assert not res.ok and res.failed_index == 0


# ---- sign_batch / export_bundle (stub only until Task 8-9 add impl hooks) ---------------

def test_stub_sign_and_export_shapes(tmp_path):
    mod = _impl("stub")
    mod.contract_reset()
    mod.contract_open_batch("B-020")
    for i, d in enumerate(drafts(3, "B-020")):
        mod.append_record("B-020", d, f"idem-x{i:04d}")
    sig = mod.sign_batch("B-020", owner=None, password="x")
    assert isinstance(sig, Signature)
    assert sig.covers.root == mod.verify_chain(mod.contract_records("B-020")).tip
    path = mod.export_bundle("B-020")
    bundle = Bundle.model_validate_json(path.read_text(encoding="utf-8"))
    assert bundle.manifest.record_count == 3
    assert mod.verify_chain(bundle.records).ok
    mod.contract_reset()
