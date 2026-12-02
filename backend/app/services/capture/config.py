"""Per-product capture configuration: the limits used by the quality gate AND served to the
browser's live checks (one config for both, so a frame that passes the preview also passes the
gate). Owner: P1.

Stored as JSON in products.capture_config_json (P2 table, keys defined here). Missing keys fall
back to the defaults below, which are starting points to be tuned on each unit's own setup photos.
"""

from __future__ import annotations

import json
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from ...db.models_core import Product
from ...db.session import SessionLocal
from ...schemas.batch import RoiTemplate


class CaptureConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # gray card: fixed box from setup (reference-image pixels); None -> colour search
    card_box: tuple[int, int, int, int] | None = None
    card_target: int = Field(default=118, ge=40, le=220)  # 8-bit level the card is normalised to
    card_clip_level: int = 250  # a card this bright is overexposed: normalisation impossible
    card_max_std: float = 12.0  # a real card is flat; more texture means it is covered or wrong

    # gate limits
    min_sharpness: float = 60.0  # variance of the Laplacian on the ROI
    min_light: float = 0.20  # card mean / 255 before normalisation
    max_light: float = 0.90
    max_cast: float = 0.10  # (max - min) / mean of the card's B, G, R means
    min_shadow_ratio: float = 0.55  # darkest / brightest ROI quadrant after normalisation
    glare_lock_pct: float = 15.0  # glare share of the ROI (after baseline) that locks the scan
    glare_v_min: int = 240  # glare pixel: very bright...
    glare_s_max: int = 40  # ...and almost colourless...
    glare_min_blob_frac: float = 0.0005  # ...in a blob at least this share of the ROI

    # model input
    input_size: int = Field(default=224, ge=64, le=1024)
    use_clahe: bool = False
    align: bool = True
    min_align_matches: int = 12


class ProductCapture(BaseModel):
    """Everything the gate and the preprocessing need for one product."""

    product_id: str
    config: CaptureConfig
    roi: RoiTemplate | None
    glare_baseline_pct: Decimal = Decimal("0")


def load(product_id: str) -> ProductCapture:
    """Read the product's capture settings. Unknown products get defaults and no ROI."""
    with SessionLocal() as s:
        p = s.get(Product, product_id)
        if p is None:
            return ProductCapture(product_id=product_id, config=CaptureConfig(), roi=None)
        cfg = CaptureConfig.model_validate(json.loads(p.capture_config_json or "{}"))
        roi = RoiTemplate.model_validate(json.loads(p.roi_json)) if p.roi_json else None
        baseline = Decimal(p.glare_baseline_pct) if p.glare_baseline_pct else Decimal("0")
        return ProductCapture(product_id=product_id, config=cfg, roi=roi, glare_baseline_pct=baseline)
