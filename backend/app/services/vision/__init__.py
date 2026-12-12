"""Vision service interface (Section 3.3). Provider: P1. Switch: USE_STUBS_VISION.

This switch file is owned by P2; stub.py and impl.py are owned by P1.
Call these functions, never stub.py or impl.py directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...core.switch import resolve

if TYPE_CHECKING:
    from ...schemas.detection import DetectionResult


def detect(frames: list[bytes], product_id: str) -> "DetectionResult":
    """Score 2-3 frames. Raises DomainError NO_MODEL if no memory bank exists."""
    return resolve("vision", "detect")(frames, product_id)


def calibrate(product_id: str) -> Any:
    """Held-out thresholds, status "provisional". Returns Thresholds (P1 to define)."""
    return resolve("vision", "calibrate")(product_id)


def health_check(product_id: str) -> list[Any]:
    """Flag outlier and near-duplicate setup samples. Returns list[SampleFlag] (P1 to define)."""
    return resolve("vision", "health_check")(product_id)


def rescan_score(frames: list[bytes], model_ref: str) -> "DetectionResult":
    """Same as detect() but with the model shipped in the bundle."""
    return resolve("vision", "rescan_score")(frames, model_ref)


# PROPOSED additions (contract log C-009, C-010). Needed by P2 batch creation and completion.


def current_model(product_id: str) -> dict[str, Any]:
    """{"model_version": str, "threshold_pass": SixDec, "threshold_unsure": SixDec,
    "status": "provisional" | "confirmed"}: what a new batch pins."""
    return resolve("vision", "current_model")(product_id)


def pending_scans(batch_id: str) -> list[str]:
    """Serial IDs of scans waiting for an operator decision. Blocks batch completion."""
    return resolve("vision", "pending_scans")(batch_id)


def threshold_label(model_version: str | None, threshold_pass: str | None,
                    threshold_unsure: str | None) -> str | None:
    """Display label of the labelled thresholds (C-067) a batch pinned, or None (C-070).
    Read-only, for the owner's batch page; never hashed or signed."""
    return resolve("vision", "threshold_label")(model_version, threshold_pass, threshold_unsure)


# PROPOSED additions (contract log C-048, C-055). Used by P1's scan route only.


def score_for_scan(frames: list[bytes], model_ref: str, threshold_pass: str) -> "tuple[DetectionResult, int, str | None]":
    """Score with the batch's pinned model; defect regions measured at the batch's pinned PASS
    threshold. Returns (result, representative frame index, sha256 of its network input)."""
    return resolve("vision", "score_for_scan")(frames, model_ref, threshold_pass)


def read_lot_card(frame: bytes, roi: dict | None) -> str | None:
    """Lot code from the lot card's QR code outside the ROI, or None when not readable."""
    return resolve("vision", "read_lot_card")(frame, roi)
