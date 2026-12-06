"""End to end, through the HTTP API, the exact sequence the owner console performs (Task 10):
setup -> rules -> signing key -> batch -> scans -> dashboard -> complete -> sign -> bundle.

P1's scan route and P3's report manifest are replaced by fakes; everything else is real.
"""

from __future__ import annotations

from backend.app.services import report, vision
from backend.app.services.rules.dispatch import stats_from_records
from backend.app.services.trust.append import append_record, records_for_batch
from backend.app.services.trust.bundle_verify import verify_bundle
from tests.fixtures import draft, sha
from tests.p2.conftest import OWNER_PW
from tests.p2.test_batches import ROI, FakeVision


def test_owner_console_flow(world, monkeypatch):
    fv = FakeVision()
    monkeypatch.setattr(vision, "current_model", fv.current_model)
    monkeypatch.setattr(vision, "pending_scans", fv.pending_scans)

    def manifest(batch_id):  # stands in for P3's report.manifest()
        recs = records_for_batch(batch_id)
        _, fig = stats_from_records(recs, 4)
        return {"batch_id": batch_id, "scanned": fig.scanned, "pass": fig.final_pass,
                "fail": fig.final_fail, "defect_rate": fig.defect_rate, "flags": []}

    monkeypatch.setattr(report, "manifest", manifest)
    c, H = world.client, world.auth("A_owner")

    # 1 setup: product, ROI, lock
    pid = c.post("/products", json={"name": "Printed carton"}, headers=H).json()["product_id"]
    assert c.put(f"/products/{pid}/roi", json=ROI, headers=H).status_code == 200
    # 2 rules: draft, confirm each, activate
    rs = c.post(f"/products/{pid}/rule-sets", headers=H, json={
        "provenance": "buyer", "source_text": "ACME spec rev 3",
        "rules": [{"defect_type": "stain", "action": "reject", "max_area_pct": "2.000000"}]}).json()
    c.post(f"/rule-sets/{rs['rule_set_id']}/rules/stain/confirm", headers=H)
    assert c.post(f"/rule-sets/{rs['rule_set_id']}/activate", headers=H).json()["status"] == "active"
    # 3 signing key
    key = c.post("/signoff/key", json={"password": OWNER_PW["U-A"]}, headers=H).json()
    # 4 open a batch with buyer limits
    batch = c.post("/batches", headers=H, json={
        "product_id": pid, "lot_id": "LOT-E2E", "size": 4,
        "buyer_limits": {"max_defect_rate": "0.250000", "min_coverage": "1.000000"}}).json()
    bid = batch["batch_id"]
    assert batch["allowed_actions"] == ["complete"]
    # 5 operators scan (P1's route would do this)
    for i, final in enumerate(["pass", "pass", "pass", "fail"]):
        append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-{i:04d}", final_verdict=final,
                                 image_sha256_full=sha(f"photo-{bid}-{i}"), operator_id="u-a-op"),
                      f"idem-e2e-{i}")
    # 6 dashboard
    dash = c.get(f"/batches/{bid}/dashboard", headers=H).json()
    assert dash["figures"]["scanned"] == 4 and dash["yield_rate"] == "0.750000"
    assert dash["dispatch"]["decision"] == "ready"
    # 7 complete, then sign
    assert c.post(f"/batches/{bid}/complete", headers=H).json()["allowed_actions"] == ["reopen", "sign"]
    signed = c.post(f"/batches/{bid}/sign", headers=H,
                    json={"password": OWNER_PW["U-A"], "buyer_email": "qa@buyer.example"}).json()
    assert signed["status"] == "signed" and signed["signature"]["fingerprint"] == key["fingerprint"]
    after = c.get(f"/batches/{bid}", headers=H).json()
    assert after["status"] == "signed" and after["allowed_actions"] == ["amend", "download"]
    # 8 the buyer downloads the bundle with the magic link and it verifies
    buyer = {"Authorization": f"Bearer {signed['buyer_link']['token']}"}
    bundle = c.get(f"/batches/{bid}/bundle", headers=buyer).json()
    rep = verify_bundle(bundle, buyer_root=signed["signature"]["covers"]["root"],
                        expected_fingerprint=key["fingerprint"])
    assert rep.ok and rep.label == "Records Intact"
    # 9 the signed batch stays locked
    assert c.post(f"/batches/{bid}/complete", headers=H).status_code == 409
