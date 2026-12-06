"""End to end with the REAL report manifest (USE_STUBS_REPORT=false): sign a batch through P2's
real /sign route, export the bundle, and the verifier reports Records Intact with every count
field present and recomputed from the records (C-043)."""

from __future__ import annotations

import pytest

from backend.app.config import get_settings
from backend.app.db.models_core import Batch, RuleSetRow
from backend.app.db.session import WriteSession
from backend.app.services import report, vision
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from backend.app.services.trust.bundle_verify import COUNT_FIELDS, recompute_counts, verify_bundle
from tests.fixtures import draft, sha
from tests.p2.conftest import OWNER_PW, clock, world  # noqa: F401  (P2's fixtures, used read-only)

FAIL = {"ai_verdict": "fail", "final_verdict": "fail", "defect_type": "stain",
        "severity_pct": "3.000000", "rule_id": "R-stain-v1", "rule_result": "reject"}
UNSURE_PASS = {"ai_verdict": "unsure", "final_verdict": "pass",
               "human_override": {"operator_id": "u-a-op", "decision": "pass", "reason": "clean"}}


@pytest.fixture
def real_report(monkeypatch):
    monkeypatch.setattr(get_settings(), "USE_STUBS_REPORT", False)
    monkeypatch.setattr(vision, "pending_scans", lambda batch_id: [])


def test_signed_with_the_real_manifest_the_bundle_is_records_intact(world, real_report):  # noqa: F811
    bid = "B-P3-E2E"
    testing.make_open_batch(bid, unit_id="U-A", product_id="P-A", size=4, lot_id="LOT-P3-E2E")
    with WriteSession.begin() as s:
        rs = s.get(RuleSetRow, world.ids["rule_set_id"])
        b = s.get(Batch, bid)
        b.rule_set_id, b.rule_set_version, b.rules_sha256 = rs.rule_set_id, rs.version, rs.sha256
        b.buyer_limits_json = '{"max_defect_rate":"0.300000","min_coverage":"1.000000"}'
    for i, extra in enumerate([{}, {}, FAIL, UNSURE_PASS]):
        append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-{i:04d}", model_version="pm-test",
                                 image_sha256_full=sha(f"{bid}-{i}"), **extra), f"idem-e2e-{i}")
    testing.set_batch_status(bid, "complete")

    H = world.auth("A_owner")
    key = world.client.post("/signoff/key", json={"password": OWNER_PW["U-A"]}, headers=H)
    assert key.status_code == 201, key.text
    signed = world.client.post(f"/batches/{bid}/sign", json={"password": OWNER_PW["U-A"]}, headers=H)
    assert signed.status_code == 200, signed.text

    bundle = world.client.get(f"/batches/{bid}/bundle", headers=H)
    assert bundle.status_code == 200, bundle.text
    bundle = bundle.json()
    rm = bundle["report_manifest"]
    assert rm["generator"] == "services/report/manifest_builder.py"
    assert set(COUNT_FIELDS) <= set(rm)  # every count is present, so the verifier checks all of them
    assert {f: rm[f] for f in COUNT_FIELDS} == recompute_counts(bundle["records"]) == {
        "scanned": 4, "pass": 3, "fail": 1, "unsure_resolved": 1, "defect_rate": "0.250000"}

    rep = verify_bundle(bundle, buyer_root=signed.json()["signature"]["covers"]["root"],
                        expected_fingerprint=key.json()["fingerprint"])
    assert rep.ok and rep.label == "Records Intact", [c for c in rep.checks if c.status == "fail"]
    assert rep.status("manifest") == "pass"


def test_a_tampered_count_in_the_bundle_is_caught(world, real_report):  # noqa: F811
    """The real manifest's counts are what the verifier recomputes: editing one fails the check."""
    test_signed_with_the_real_manifest_the_bundle_is_records_intact(world, None)
    bundle = world.client.get("/batches/B-P3-E2E/bundle", headers=world.auth("A_owner")).json()
    bundle["report_manifest"]["fail"] = 0
    assert verify_bundle(bundle).status("manifest") == "fail"
