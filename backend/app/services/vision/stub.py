"""Deterministic stub of the vision service. Owner: P1.

Same shapes as the real code (six-decimal strings, never floats), and the same input always
gives the same output: the score is derived from the SHA-256 of the first frame, so different
photos land in different bands (about 40% PASS, 20% UNSURE, 40% FAIL with these thresholds).

Special product id "NO-MODEL" raises NO_MODEL, so callers can test that path.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal

from ...core.errors import DomainError
from ...schemas.common import fmt6
from ...schemas.detection import DetectionResult, GateResult, Region, SampleFlag, Thresholds

STUB_MODEL = "stub-pm-1"
T_PASS, T_UNSURE = "0.410000", "0.550000"
MICRO = Decimal(1_000_000)


def _gate() -> GateResult:
    return GateResult(ok=True, messages=[], lighting_score="0.820000", sharpness="140.000000",
                      checks={"gray_card": "pass", "sharpness": "pass", "brightness": "pass",
                              "colour_cast": "pass", "glare": "pass"},
                      glare_pct="0.000000", aligned=True)


def _result(frames: list[bytes], model_version: str) -> DetectionResult:
    if not frames or not frames[0]:
        raise DomainError("BAD_SHAPE", "no frame received")
    n = int(hashlib.sha256(frames[0]).hexdigest()[:8], 16) % 1000
    score = fmt6(Decimal(150_000 + n * 700) / MICRO)  # "0.150000" .. "0.849300"
    regions = []
    if Decimal(score) > Decimal(T_PASS):
        area = fmt6(Decimal(n % 50 + 5) / 10)  # "0.500000" .. "5.400000" % of the ROI
        regions = [Region(box=(20, 30, 40, 25), area_pct_of_roi=area)]
    return DetectionResult(ok=True, reason=None, score=score, anomaly_map_path=None,
                           glare_masked_pct="0.000000", regions=regions, model_version=model_version,
                           threshold_pass=T_PASS, threshold_unsure=T_UNSURE, gate=_gate())


def detect(frames: list[bytes], product_id: str) -> DetectionResult:
    if product_id == "NO-MODEL":
        raise DomainError("NO_MODEL", f"no memory bank for product {product_id}")
    return _result(frames, STUB_MODEL)


def rescan_score(frames: list[bytes], model_ref: str) -> DetectionResult:
    return _result(frames, model_ref)


def read_lot_card(frame: bytes, roi: dict | None) -> str | None:
    return None  # "not readable": lot_card_match stays null, never a guessed mismatch


def score_for_scan(frames: list[bytes], model_ref: str, threshold_pass: str) -> tuple[DetectionResult, int, str]:
    """(result, representative frame index, sha256 of the inference input). A frame without a
    JPEG/PNG signature is rejected like the real gate would, so the scan UI can be tested."""
    if frames and frames[0][:3] != b"\xff\xd8\xff" and frames[0][:4] != b"\x89PNG":
        gate = GateResult(ok=False, messages=["The photo could not be read: capture again"],
                          checks={"decode": "fail"}, lighting_score="0.000000", sharpness="0.000000")
        return (DetectionResult(ok=False, reason="gate_failed", score=None, anomaly_map_path=None,
                                glare_masked_pct="0.000000", regions=[], model_version=model_ref,
                                threshold_pass=T_PASS, threshold_unsure=T_UNSURE, gate=gate), 0, "")
    r = _result(frames, model_ref)
    if Decimal(r.score) <= Decimal(threshold_pass):
        r = r.model_copy(update={"regions": []})
    return r, 0, hashlib.sha256(b"stub-inference:" + frames[0]).hexdigest()


def calibrate(product_id: str) -> Thresholds:
    return Thresholds(product_id=product_id, model_version=STUB_MODEL, threshold_pass=T_PASS,
                      threshold_unsure=T_UNSURE, status="provisional", n_samples=20,
                      heldout_max="0.390000", heldout_median="0.300000", margin="0.020000",
                      band="0.140000", computed_at="2026-01-01T00:00:00.000Z")


def health_check(product_id: str) -> list[SampleFlag]:
    return []


def current_model(product_id: str) -> dict:
    return {"model_version": STUB_MODEL, "threshold_pass": T_PASS,
            "threshold_unsure": T_UNSURE, "status": "provisional"}


def threshold_label(model_version: str | None, threshold_pass: str | None,
                    threshold_unsure: str | None) -> str | None:
    return None  # the stub's thresholds carry no label


def pending_scans(batch_id: str) -> list[str]:
    """Pending scans are real rows written by the scan route (also in stub mode), so the stub
    reads them too: completion is blocked the same way while the detector is stubbed."""
    from sqlalchemy import select
    from sqlalchemy.exc import OperationalError

    from ...db.models_vision import ScoredScan
    from ...db.session import SessionLocal

    try:
        with SessionLocal() as s:
            return list(s.scalars(select(ScoredScan.serial_id).where(ScoredScan.batch_id == batch_id,
                                                                     ScoredScan.status == "pending")
                                  .order_by(ScoredScan.seq)))
    except OperationalError:  # tables not created yet
        return []
