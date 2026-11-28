"""Canonical JSON, golden vectors (Python and JavaScript) and the hash chain. P2 Task 2."""

from __future__ import annotations

import copy
import datetime as dt
import importlib.util
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from backend.app.schemas.common import GENESIS_HASH
from backend.app.services.trust.canonical import (
    CanonicalError,
    canonical,
    canonical_sha256,
    check,
)
from backend.app.services.trust.hashchain import build_chain, link, record_hash, tip_of, verify
from tests.fixtures import drafts

HERE = Path(__file__).parent
REPO_ROOT = HERE.parents[1]
VECTORS = json.loads((HERE / "golden_vectors.json").read_text(encoding="utf-8"))


# ---- canonical() ------------------------------------------------------------------------

def test_sorted_keys_no_spaces_utf8():
    assert canonical({"b": 1, "a": [True, None, "é"]}) == '{"a":[true,null,"é"],"b":1}'.encode()


@pytest.mark.parametrize("bad, where", [
    ({"score": 0.3125}, "score"),
    ({"x": [1, 2.0]}, "x[1]"),
    ({"n": 2**53}, "n"),
    ({"n": -(2**53)}, "n"),
    ({"s": "é"}, "s"),
    ({"café": 1}, "<root>"),
    ({1: "a"}, "<root>"),
    ({"s": "\ud800"}, "s"),
    ({"d": Decimal("0.3")}, "d"),
    ({"t": dt.datetime(2026, 1, 1)}, "t"),
    ({"t": (1, 2)}, "t"),
    ({"b": b"bytes"}, "b"),
    ({"n": float("nan")}, "n"),
])
def test_refuses_unhashable_values_and_says_where(bad, where):
    with pytest.raises(CanonicalError) as e:
        canonical(bad)
    assert e.value.path == where


def test_bool_is_not_treated_as_int():
    assert canonical([True, False, 1, 0]) == b"[true,false,1,0]"


def test_largest_safe_integers_pass():
    check({"max": 2**53 - 1, "min": -(2**53 - 1)})


# ---- golden vectors ---------------------------------------------------------------------

@pytest.mark.parametrize("vec", VECTORS["accept"], ids=lambda v: v["name"])
def test_golden_accept(vec):
    assert canonical(vec["input"]).decode("utf-8") == vec["canonical"]
    assert canonical_sha256(vec["input"]) == vec["sha256"]


@pytest.mark.parametrize("vec", VECTORS["reject"], ids=lambda v: v["name"])
def test_golden_reject(vec):
    try:
        value = json.loads(vec["json"])
    except ValueError:
        return  # not valid JSON at all
    with pytest.raises(CanonicalError):
        canonical(value)


def test_golden_file_matches_generator():
    spec = importlib.util.spec_from_file_location("mgv", HERE / "make_golden_vectors.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert json.loads(mod.render()) == VECTORS, "re-run tests/p2/make_golden_vectors.py"


def test_known_digest_of_empty_object():
    # Independent anchor: sha256("{}") is a published constant.
    assert canonical_sha256({}) == "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_golden_vectors_in_javascript():
    result = subprocess.run(
        ["node", str(REPO_ROOT / "verifier" / "tests" / "golden_vectors.test.mjs")],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# ---- hash chain -------------------------------------------------------------------------

def _records(n: int) -> list[dict]:
    return [dict(d, timestamp=f"2026-11-26T09:{i // 60:02d}:{i % 60:02d}.000Z")
            for i, d in enumerate(drafts(n))]


def test_link_does_not_mutate_input():
    r = _records(1)[0]
    linked, h = link(GENESIS_HASH, r)
    assert "prev_record_hash" not in r
    assert linked["prev_record_hash"] == GENESIS_HASH and h == record_hash(linked)


def test_built_chain_verifies_and_tip_matches():
    recs, tip = build_chain(_records(10))
    res = verify(recs)
    assert res.ok and res.tip == tip == tip_of(recs)


def test_empty_chain():
    res = verify([])
    assert res.ok and res.tip == GENESIS_HASH


@pytest.mark.parametrize("i", [0, 3, 8])
def test_editing_any_record_but_the_last_fails_at_that_record(i):
    recs, _ = build_chain(_records(10))
    recs[i]["final_verdict"] = "fail"
    res = verify(recs)
    assert not res.ok and res.failed_check == "chain" and res.failed_index == i
    assert recs[i]["serial_id"] in res.reason


def test_editing_the_last_record_changes_the_tip():
    recs, tip = build_chain(_records(5))
    recs[-1]["final_verdict"] = "fail"
    res = verify(recs)
    assert res.ok and res.tip != tip  # caught by the signed root / buyer root, not the chain


def test_deleting_a_record_breaks_the_chain():
    recs, _ = build_chain(_records(6))
    del recs[2]
    assert not verify(recs).ok


def test_reordering_breaks_the_chain():
    recs, _ = build_chain(_records(6))
    recs[1], recs[2] = recs[2], recs[1]
    assert not verify(recs).ok


def test_inserting_a_record_breaks_the_chain():
    recs, _ = build_chain(_records(6))
    recs.insert(3, copy.deepcopy(recs[3]))
    assert not verify(recs).ok


def test_wrong_genesis_fails_at_zero():
    recs, _ = build_chain(_records(3))
    recs[0]["prev_record_hash"] = "1" * 64
    res = verify(recs)
    assert not res.ok and res.failed_index == 0


def test_float_smuggled_into_a_record_is_reported():
    recs, _ = build_chain(_records(3))
    recs[2]["detector_score"] = 0.3125
    res = verify(recs)
    assert not res.ok and res.failed_check == "records" and res.failed_index == 2


def test_key_order_in_the_file_does_not_matter():
    recs, tip = build_chain(_records(3))
    shuffled = [dict(reversed(list(r.items()))) for r in recs]
    assert verify(shuffled).tip == tip
