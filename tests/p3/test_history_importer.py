"""services/history/importer.py (P3 Task 9): verify first, idempotent, refusals audited.

Uses P2's sample bundles (verifier/sample_bundle/): the good one, the naive edit (tampered) and
the edit that was re-chained and re-signed with another key (resigned). The buyer-held root and
the owner fingerprint come from seed_demo's own key and output, never from the bundle tested.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select

from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.core.rbac import Principal, Role
from backend.app.db.models_buyer import BatchStatsRow, HistoryImport
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.services import history
from backend.app.services.history import importer
from backend.app.services.trust.bundle_verify import recompute_counts
from backend.app.services.trust.keys import fingerprint
from backend.app.services.trust.signing import demo_private_key, public_key_raw
from backend.app.services.trust.testing import ensure_tables

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "verifier" / "sample_bundle"
GOOD, TAMPERED, RESIGNED = SAMPLES / "bundle.json", SAMPLES / "bundle_tampered.json", SAMPLES / "bundle_resigned.json"
SIX = re.compile(r"^\d+\.\d{6}$")
UNIT = "U-01"


def _seed_demo():
    spec = importlib.util.spec_from_file_location("seed_demo_hist", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SEED_DEMO = _seed_demo()
OWNER_FP = fingerprint(public_key_raw(demo_private_key(SEED_DEMO.OWNER_KEY_LABEL)))
BUYER_ROOT = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))["buyer_held_root"]


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "DATA_DIR", tmp_path / "data")
    ensure_tables()
    with WriteSession.begin() as s:
        s.execute(delete(BatchStatsRow))
        s.execute(delete(HistoryImport))


def imp(path: Path, root: str = BUYER_ROOT, fp: str = OWNER_FP):
    return history.import_bundle(path, unit_id=UNIT, created_by="u-01-owner", buyer_root=root,
                                 expected_fingerprint=fp)


def counts() -> tuple[int, int]:
    with SessionLocal() as s:  # a fresh session: sees only committed rows
        return (s.scalar(select(func.count()).select_from(BatchStatsRow)),
                s.scalar(select(func.count()).select_from(HistoryImport)))


def audit() -> list[tuple[str, str | None, str | None]]:
    with SessionLocal() as s:
        return [(r.status, r.batch_id, r.reason) for r in s.scalars(select(HistoryImport).order_by(HistoryImport.id))]


def refused(path: Path, **kw) -> DomainError:
    with pytest.raises(DomainError) as e:
        imp(path, **kw)
    return e.value


# ---- the package --------------------------------------------------------------------------

def test_history_import_bundle_is_the_function():
    importlib.import_module("backend.app.services.history.importer")
    assert history.import_bundle is importer.import_bundle and callable(history.import_bundle)
    assert not (Path(importer.__file__).parent / "import_bundle.py").exists()


def test_the_owner_fingerprint_comes_from_seed_demos_key():
    expected = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))
    assert OWNER_FP == expected["owner_fingerprint"]  # seed_demo's output agrees with its key


# ---- a good bundle ---------------------------------------------------------------------------

def test_the_good_sample_bundle_imports():
    s = imp(GOOD)
    assert (s.batch_id, s.scanned, s.fail, s.defect_rate, s.seeded) == ("B-014", 100, 10, "0.100000", True)
    assert counts() == (1, 1) and audit()[0][:2] == ("imported", "B-014")


def test_counts_equal_recompute_counts():
    s = imp(GOOD)
    c = recompute_counts(json.loads(GOOD.read_text(encoding="utf-8"))["records"])
    assert (s.scanned, s.pass_, s.fail, s.unsure_resolved, s.defect_rate) == \
        (c["scanned"], c["pass"], c["fail"], c["unsure_resolved"], c["defect_rate"])


def test_a_second_import_changes_neither_table():
    first = imp(GOOD)
    before = counts()
    with SessionLocal() as s:
        row_before = [(r.id, r.imported_at) for r in s.scalars(select(BatchStatsRow))]
    assert imp(GOOD) == first
    assert counts() == before == (1, 1)
    with SessionLocal() as s:
        assert [(r.id, r.imported_at) for r in s.scalars(select(BatchStatsRow))] == row_before


def test_stored_values_are_six_decimal_strings_never_floats():
    imp(GOOD)
    with SessionLocal() as s:
        r = s.scalars(select(BatchStatsRow)).one()
    assert isinstance(r.defect_rate, str) and SIX.match(r.defect_rate)
    assert all(not isinstance(getattr(r, c.name), float) for c in BatchStatsRow.__table__.columns)
    assert all(isinstance(v, int) for v in json.loads(r.defect_mix_json).values())
    assert (r.bundle_sha256, r.unit_id) == (hashlib.sha256(GOOD.read_bytes()).hexdigest(), UNIT)


# ---- refusals: nothing in batch_stats, one committed audit row ----------------------------------

def test_the_tampered_bundle_is_refused():
    e = refused(TAMPERED)
    assert e.code.value == "VERIFY_FAILED" and "chain" in e.message
    assert counts() == (0, 1)
    status, batch_id, reason = audit()[0]
    assert (status, batch_id) == ("refused", "B-014") and reason.startswith("VERIFY_FAILED") and "chain" in reason


def test_the_resigned_bundle_is_refused():
    """Hashes, chain and signature all pass; only the buyer-held root and fingerprint catch it."""
    e = refused(RESIGNED)
    assert e.code.value == "VERIFY_FAILED" and "buyer" in e.message
    assert counts() == (0, 1) and audit()[0][0] == "refused"


@pytest.mark.parametrize("root, fp", [("", OWNER_FP), (BUYER_ROOT, ""), ("  ", "  "), ("", "")])
def test_a_missing_root_or_fingerprint_is_refused(root, fp):
    e = refused(GOOD, root=root, fp=fp)
    assert e.code.value == "VERIFY_FAILED" and "required" in e.message
    assert counts() == (0, 1)


def test_a_wrong_root_or_fingerprint_is_refused():
    assert refused(GOOD, root="0" * 64).code.value == "VERIFY_FAILED"
    assert refused(GOOD, fp="0000000000000000").code.value == "VERIFY_FAILED"
    assert counts() == (0, 2)


def test_an_unreadable_file_is_refused(tmp_path):
    junk = tmp_path / "junk.json"
    junk.write_bytes(b"\x00not json")
    assert refused(junk).code.value == "BAD_SHAPE"
    assert refused(tmp_path / "missing.json").code.value == "BAD_SHAPE"
    assert counts() == (0, 2) and [a[1] for a in audit()] == [None, None]


def test_signed_at_before_the_last_record_is_refused(tmp_path):
    """signed_at is not covered by the signature, so verify_bundle passes; the importer checks it."""
    bundle = json.loads(GOOD.read_text(encoding="utf-8"))
    bundle["signature"]["signed_at"] = "2026-11-26T09:30:00.000Z"  # mid-shift, before the last scan
    path = tmp_path / "early.json"
    path.write_text(json.dumps(bundle), encoding="utf-8")
    e = refused(path)
    assert e.code.value == "VERIFY_FAILED" and "signed_at" in e.message
    assert counts() == (0, 1)


def test_the_audit_row_is_committed_even_though_the_import_raises():
    """The refusal commits its own transaction before raising: a brand-new connection sees it."""
    with pytest.raises(DomainError):
        imp(TAMPERED)
    with SessionLocal() as fresh:
        rows = list(fresh.scalars(select(HistoryImport)))
        assert [(r.status, r.unit_id, r.created_by) for r in rows] == [("refused", UNIT, "u-01-owner")]
        assert fresh.scalar(select(func.count()).select_from(BatchStatsRow)) == 0


def test_a_refusal_after_a_good_import_leaves_the_good_row():
    imp(GOOD)
    with pytest.raises(DomainError):
        imp(TAMPERED)
    assert counts() == (1, 2) and [a[0] for a in audit()] == ["imported", "refused"]


# ---- the server's own signed batch ---------------------------------------------------------------

@pytest.fixture
def b014_in_db(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "USE_STUBS_TRUST", False)
    SEED_DEMO.main(out_dir=tmp_path / "seed", load_db=True)
    return "B-014"


OWNER = Principal(role=Role.OWNER, unit_id=UNIT, user_id="u-01-owner")


def test_import_signed_batch_uses_the_stored_root_and_fingerprint(b014_in_db):
    stats, created = importer.import_signed_batch(b014_in_db, OWNER)
    assert created and (stats.batch_id, stats.fail, stats.key_fingerprint) == ("B-014", 10, OWNER_FP)
    again, created_again = importer.import_signed_batch(b014_in_db, OWNER)
    assert not created_again and again == stats and counts() == (1, 1)


def test_import_signed_batch_refuses_another_units_batch(b014_in_db):
    with pytest.raises(DomainError) as e:
        importer.import_signed_batch(b014_in_db, Principal(role=Role.OWNER, unit_id="U-OTHER", user_id="x"))
    assert e.value.code.value == "NOT_FOUND" and counts() == (0, 0)


def test_import_signed_batch_refuses_an_unsigned_batch(b014_in_db):
    from backend.app.services.trust import testing

    testing.make_open_batch("B-HIST-OPEN", unit_id=UNIT, product_id="P01", size=10)
    with pytest.raises(DomainError) as e:
        importer.import_signed_batch("B-HIST-OPEN", OWNER)
    assert e.value.code.value == "BAD_TRANSITION" and counts() == (0, 0)
