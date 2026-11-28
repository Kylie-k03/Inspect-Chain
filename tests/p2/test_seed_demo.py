"""scripts/seed_demo.py: deterministic, contract-shaped, planted issues present, and the three
sample bundles fail exactly the way the tamper demo needs. P2 Task 2."""

from __future__ import annotations

import importlib.util
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

import pytest

from backend.app.schemas.bundle import Bundle
from backend.app.schemas.scan_record import ScanRecord
from backend.app.services.trust.canonical import canonical_sha256
from backend.app.services.trust.hashchain import verify
from backend.app.services.trust.keys import verify_signature

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_DIR = REPO_ROOT / "verifier" / "sample_bundle"


def _load_seed_module():
    spec = importlib.util.spec_from_file_location("seed_demo", REPO_ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def seed():
    return _load_seed_module()


@pytest.fixture(scope="module")
def files(seed):
    return seed.build_all()


def _sig_ok(bundle: dict) -> bool:
    s = bundle["signature"]
    return verify_signature(s["public_key"], s["covers"], s["value"])


def test_deterministic_across_runs(seed, tmp_path):
    a = seed.main(tmp_path / "a")
    b = seed.main(tmp_path / "b")
    assert a == b
    for name in a:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_committed_sample_bundle_is_up_to_date(files):
    for name, obj in files.items():
        path = SAMPLE_DIR / name
        assert path.exists(), f"run: python scripts/seed_demo.py ({name} missing)"
        assert json.loads(path.read_text(encoding="utf-8")) == obj, \
            f"{name} is stale: run python scripts/seed_demo.py"


def test_every_file_matches_the_bundle_contract(files):
    for name in ("bundle.json", "bundle_tampered.json", "bundle_resigned.json"):
        Bundle.model_validate(files[name])


def test_original_bundle_passes_every_check(files):
    b = files["bundle.json"]
    res = verify(b["records"])
    covers = b["signature"]["covers"]
    assert res.ok and res.tip == covers["root"]
    assert _sig_ok(b)
    assert canonical_sha256(b["report_manifest"]) == covers["manifest"]
    assert canonical_sha256(b["rules"]) == covers["rules"]
    assert b["manifest"]["key_fingerprint"] == b["signature"]["fingerprint"]
    for r in b["records"]:
        ScanRecord.model_validate(r)


def test_manifest_counts_recompute_from_records(files):
    """The fields the verifier recomputes (proposal C-013)."""
    b = files["bundle.json"]
    recs, m = b["records"], b["report_manifest"]
    final = Counter(r["final_verdict"] for r in recs)
    assert m["scanned"] == len(recs) == 100
    assert m["pass"] == final["pass"] and m["fail"] == final["fail"]
    assert m["unsure_resolved"] == sum(r["ai_verdict"] == "unsure" for r in recs)
    assert Decimal(m["defect_rate"]) == Decimal(final["fail"]) / Decimal(len(recs))


def test_planted_issues_are_present(files):
    recs = files["bundle.json"]["records"]
    m = files["bundle.json"]["report_manifest"]
    assert set(Counter(r["ai_verdict"] for r in recs)) == {"pass", "unsure", "fail"}

    def override_rate(op):
        fails = [r for r in recs if r["operator_id"] == op and r["ai_verdict"] == "fail"]
        over = [r for r in fails if r["human_override"] and r["human_override"]["decision"] == "pass"]
        return len(over), len(fails)

    assert override_rate("op3") == (2, 5)  # 40% of FAIL calls
    assert override_rate("op1")[0] == 0 and override_rate("op2")[0] == 0

    dupes = Counter(r["image_sha256_full"] for r in recs)
    assert sum(c - 1 for c in dupes.values() if c > 1) == 3
    assert sum(Decimal(r["lighting_score"]) < Decimal("0.700000") for r in recs) == 8
    assert sum(r["lot_card_match"] is None for r in recs) == 3
    assert sum(r["lot_card_match"] is False for r in recs) == 1
    assert {r["rule_result"] for r in recs} >= {"reject", "accept", "flag"}
    assert m["dispatch"]["decision"] == "hold"
    assert m["seeded"] is True


def test_tampered_bundle_fails_at_the_edited_record(files):
    expected = files["expected.json"]["bundle_tampered.json"]
    b = files["bundle_tampered.json"]
    res = verify(b["records"])
    assert not res.ok
    assert res.failed_check == expected["failed_check"] == "chain"
    assert res.failed_index == expected["failed_index"]
    assert b["records"][res.failed_index]["serial_id"] == expected["serial_id"]


def test_resigned_bundle_is_consistent_but_not_the_buyers(files):
    orig, resigned = files["bundle.json"], files["bundle_resigned.json"]
    res = verify(resigned["records"])
    assert res.ok and res.tip == resigned["signature"]["covers"]["root"]
    assert _sig_ok(resigned)  # a valid signature, from the wrong key
    assert canonical_sha256(resigned["report_manifest"]) == resigned["signature"]["covers"]["manifest"]
    # what gives it away: the buyer already holds the original root and fingerprint
    assert res.tip != files["expected.json"]["buyer_held_root"]
    assert resigned["signature"]["fingerprint"] != orig["signature"]["fingerprint"]


def test_load_into_db_round_trips_and_is_idempotent(seed, files):
    from backend.app.db.models_core import Batch
    from backend.app.db.session import SessionLocal
    from backend.app.services.trust import testing
    from backend.app.services.trust.append import records_for_batch

    bundle = files["bundle.json"]
    testing.wipe()
    try:
        seed.load_into_db(bundle)
        seed.load_into_db(bundle)  # second run replaces, never duplicates
        recs = records_for_batch(seed.BATCH_ID)
        assert recs == bundle["records"]
        res = verify(recs)
        with SessionLocal() as s:
            batch = s.get(Batch, seed.BATCH_ID)
        assert res.ok and res.tip == batch.chain_tip == bundle["signature"]["covers"]["root"]
        assert batch.status == "signed" and batch.seeded and batch.record_count == 100
        assert batch.rules_sha256 == bundle["signature"]["covers"]["rules"]
        assert batch.rule_set_id == seed.SEED_RULE_SET_ID and batch.roi_json
    finally:
        testing.wipe()


def test_signature_does_not_verify_after_changing_covers(files):
    b = json.loads(json.dumps(files["bundle.json"]))
    b["signature"]["covers"]["lot"] = "LOT-SOMETHING-ELSE"
    assert not _sig_ok(b)
