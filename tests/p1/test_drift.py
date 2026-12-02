"""P1 Task 9: drift of good items towards the PASS limit."""

from __future__ import annotations

from decimal import Decimal

from backend.app.db.models_vision import ScoredScan
from backend.app.db.session import WriteSession
from backend.app.services.vision import impl
from tests.p1.test_scans import real  # noqa: F401  (fixture)
from tests.p2.conftest import clock, world  # noqa: F401


def _fill(batch_id: str, model: str, scores: list[float], verdict: str = "pass") -> None:
    with WriteSession.begin() as s:
        start = 1000 + len(s.query(ScoredScan).filter(ScoredScan.batch_id == batch_id).all())
        for i, sc in enumerate(scores):
            serial = f"{batch_id}-D{start + i}"
            s.add(ScoredScan(serial_id=serial, unit_id="U-A", batch_id=batch_id, seq=start + i, operator_id="u-a-op",
                             idem_key=f"drift-{serial}", status="recorded", ai_verdict=verdict, score=f"{sc:.6f}",
                             severity_pct="0.000000", model_version=model, image_sha256_full="a" * 64,
                             image_sha256_inference_input="b" * 64, frames_json="[]", detection_json="{}",
                             camera_id="cam", response_json="{}", created_at=f"2026-12-02T10:{i % 60:02d}:00.000Z"))


def test_drift_needs_enough_scans_then_tracks_the_position(real):
    w, b = real, real.ids["scan_batch"]
    pin = impl.current_model("P-A")
    t = impl._thresholds(impl._current_row("P-A"))
    base, limit = float(t.heldout_median), float(t.threshold_pass)

    r = w.client.get("/products/P-A/drift", headers=w.auth("A_operator")).json()
    assert r["status"] == "not_enough"

    _fill(b, pin["model_version"], [base] * 25)
    r = w.client.get("/products/P-A/drift", headers=w.auth("A_owner")).json()
    assert r["status"] == "ok" and abs(Decimal(r["position"])) < Decimal("0.01")

    _fill(b, pin["model_version"], [base + 0.85 * (limit - base)] * 50)  # the newest 50 dominate
    r = w.client.get("/products/P-A/drift", headers=w.auth("A_owner")).json()
    assert r["status"] == "drift" and "false FAILs" in r["message"]


def test_other_units_cannot_read_drift(real):
    assert real.client.get("/products/P-A/drift", headers=real.auth("B_owner")).status_code == 404
