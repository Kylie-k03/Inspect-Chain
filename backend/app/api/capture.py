"""Capture settings for the operator's camera screen (P1 Task 6). Owner: P1.

GET /products/{product_id}/capture-settings   staff   the EFFECTIVE gate config (defaults +
    the product's overrides), ROI and glare baseline. The browser's live checks use these
    exact limits, so a frame that passes the preview also passes the server's quality gate.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..core.rbac import get_or_404
from ..db.models_core import Product
from ..deps import DbSession, StaffP
from ..services.capture import config as capture_config

router = APIRouter(tags=["capture"])


@router.get("/products/{product_id}/capture-settings")
def capture_settings(product_id: str, db: DbSession, who: StaffP) -> dict:
    get_or_404(db, Product, product_id, who)
    pc = capture_config.load(product_id)
    return {"product_id": product_id, "config": pc.config.model_dump(mode="json"),
            "roi": pc.roi.model_dump(mode="json") if pc.roi else None,
            "glare_baseline_pct": f"{pc.glare_baseline_pct:.6f}"}
