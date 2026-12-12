"""Capture settings for the camera screens (P1 Task 6; buyer re-scan R-33).

GET /products/{product_id}/capture-settings   staff   the EFFECTIVE gate config (defaults +
    the product's overrides), ROI and glare baseline. The browser's live checks use these
    exact limits, so a frame that passes the preview also passes the server's quality gate.
GET /batches/{batch_id}/capture-settings      staff, or the buyer whose link names the batch:
    the same settings for the batch's product, so the buyer's re-scan screen can run the same
    live checks (R-33). Products are invisible to buyers, so the batch is the way in; another
    batch or unit is 404.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..config import get_settings
from ..core.rbac import get_or_404
from ..db.models_core import Batch, Product
from ..deps import AnyP, DbSession, StaffP
from ..services.capture import config as capture_config

router = APIRouter(tags=["capture"])


def _settings(product_id: str) -> dict:
    pc = capture_config.load(product_id)
    return {"product_id": product_id, "config": pc.config.model_dump(mode="json"),
            "roi": pc.roi.model_dump(mode="json") if pc.roi else None,
            "glare_baseline_pct": f"{pc.glare_baseline_pct:.6f}",
            "allow_file_scans": get_settings().ALLOW_FILE_SCANS}


@router.get("/products/{product_id}/capture-settings")
def capture_settings(product_id: str, db: DbSession, who: StaffP) -> dict:
    get_or_404(db, Product, product_id, who)
    return _settings(product_id)


@router.get("/batches/{batch_id}/capture-settings")
def batch_capture_settings(batch_id: str, db: DbSession, who: AnyP) -> dict:
    batch = get_or_404(db, Batch, batch_id, who)  # a buyer: only the batch their link names
    return _settings(batch.product_id)
