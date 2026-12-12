"""Demo guard for frozen thresholds (C-069). Owner: P1. No torch import: safe in stub mode.

A product whose current model carries thresholds from labelled calibration (Thresholds.method
set, e.g. the paper cup's frozen method B) must not have them replaced from the owner console
while the server runs the demo set-up (ALLOW_FILE_SCANS=true): "Build model and calibrate" and
approving a new model would recalibrate with the default good-only rule (C-051), which passes
every crushed cup there. Scripts (scripts/patchcore_cups.py install) call the vision service
directly and are not affected.
"""

from __future__ import annotations

import json

from sqlalchemy import select

from ...config import get_settings
from ...core.errors import DomainError
from ...db.models_vision import VisionModel
from ...db.session import SessionLocal


def block_model_change(product_id: str) -> None:
    """Raise BAD_TRANSITION when the product's current model has frozen (labelled) thresholds
    and photo uploads are on. Otherwise do nothing."""
    if not get_settings().ALLOW_FILE_SCANS:
        return
    with SessionLocal() as s:
        row = s.scalar(select(VisionModel).where(VisionModel.product_id == product_id,
                                                 VisionModel.is_current.is_(True)))
    if row is None or not row.thresholds_json:
        return
    method = json.loads(row.thresholds_json).get("method")
    if method:
        raise DomainError(
            "BAD_TRANSITION",
            f"Product {product_id} uses frozen thresholds ({method}, model {row.model_version}). Building "
            "or approving a new model is blocked while photo uploads are on (ALLOW_FILE_SCANS=true): it "
            "would replace them with the default rule, which passes crushed cups.",
            {"product_id": product_id, "model_version": row.model_version, "method": method})
