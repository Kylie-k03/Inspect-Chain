"""Products and batches: request/response shapes and the pinned-model contract. Owner: P2.

ModelPin is the shape vision.current_model(product_id) returns (proposal C-009): what a new
batch copies, so a later recalibration never changes a running batch.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import Sha256Hex, SixDec, ThresholdStatus
from .rule_set import BuyerLimits

BatchStatus = Literal["open", "complete", "signed", "amended"]


class ModelPin(BaseModel):
    """Returned by vision.current_model(product_id). Copied into every new batch."""

    model_config = ConfigDict(extra="forbid", strict=True)

    model_version: str = Field(min_length=1, max_length=128)
    threshold_pass: SixDec
    threshold_unsure: SixDec
    status: ThresholdStatus

    @model_validator(mode="after")
    def _ordered(self) -> "ModelPin":
        if not Decimal("0") < Decimal(self.threshold_pass) < Decimal(self.threshold_unsure):
            raise ValueError("thresholds must satisfy 0 < pass < unsure")
        return self


class RoiTemplate(BaseModel):
    """The locked inspection region, in pixels of the reference capture. Severity is always a
    percentage of this region."""

    model_config = ConfigDict(extra="forbid", strict=True)

    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)
    ref_width: int = Field(gt=0)
    ref_height: int = Field(gt=0)

    @model_validator(mode="after")
    def _inside(self) -> "RoiTemplate":
        if self.x + self.w > self.ref_width or self.y + self.h > self.ref_height:
            raise ValueError("the ROI must lie inside the reference image")
        return self


# ---- products -----------------------------------------------------------------------------

class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)


class CaptureConfigUpdate(BaseModel):
    """Per-product capture settings measured at setup. capture_config holds the quality-gate
    thresholds P1 serves to both the browser and the server (P1 defines its keys)."""

    model_config = ConfigDict(extra="forbid")

    glare_baseline_pct: SixDec | None = None
    detection_limit_pct: SixDec | None = None
    capture_config: dict[str, Any] | None = None
    camera_profile: dict[str, Any] | None = None


class ProductOut(BaseModel):
    product_id: str
    name: str
    roi: RoiTemplate | None
    roi_locked: bool
    glare_baseline_pct: str | None
    detection_limit_pct: str | None
    capture_config: dict[str, Any] | None
    camera_profile: dict[str, Any] | None
    active_rule_set_version: str | None


# ---- batches ------------------------------------------------------------------------------

class BatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    lot_id: str = Field(min_length=1, max_length=100)  # consignment code printed on the lot card
    size: int = Field(ge=1, le=1_000_000)  # items in the batch (coverage = scanned / size)
    buyer_limits: BuyerLimits | None = None  # dispatch limits from the buyer


class BatchOut(BaseModel):
    batch_id: str
    product_id: str
    lot_id: str
    size: int
    status: BatchStatus
    record_count: int
    chain_tip: str | None
    model_version: str | None
    threshold_pass: str | None
    threshold_unsure: str | None
    threshold_status: str | None
    threshold_label: str | None = None  # C-070: display only, from the vision service; not pinned, hashed or signed
    rule_set_version: str | None
    rules_sha256: Sha256Hex | None
    roi: RoiTemplate | None
    buyer_limits: BuyerLimits | None
    seeded: bool
    created_at: str
    completed_at: str | None
    signed_at: str | None
    allowed_actions: list[str] = []  # for the caller's role: complete, reopen, sign, amend, download, scan


class PendingScansOut(BaseModel):
    batch_id: str
    pending: list[str]  # serial ids waiting for an operator decision
