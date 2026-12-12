"""Detection contracts. OWNER: P1.

Section 3.2 shapes, plus Thresholds (returned by calibrate()) and SampleFlag (returned by
health_check()). Every score and percentage is a six-decimal string, never a float.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import CheckResult, SixDec, ThresholdStatus, UtcTimestamp


class Region(BaseModel):
    model_config = ConfigDict(extra="forbid")

    box: tuple[int, int, int, int]  # x, y, w, h in ROI pixel coordinates of the stored heatmap
    area_pct_of_roi: SixDec  # "2.350000"


class GateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    messages: list[str]  # operator instructions, one per failed check
    checks: dict[str, CheckResult]  # name -> "pass" or "fail"
    lighting_score: SixDec  # "0.820000"
    sharpness: SixDec
    # C-047 additions (optional, backward compatible)
    glare_pct: SixDec = "0.000000"  # glare share of the ROI after the product baseline
    aligned: bool | None = None  # None: alignment not attempted


class DetectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    reason: Literal["gate_failed", "glare_lock", "no_model"] | None
    score: SixDec | None  # masked image score, six decimals
    anomaly_map_path: str | None
    glare_masked_pct: SixDec
    regions: list[Region]
    model_version: str  # hash of memory bank + backbone + input size
    threshold_pass: SixDec
    threshold_unsure: SixDec
    gate: GateResult


class Thresholds(BaseModel):
    """Returned by vision.calibrate(): held-out (leave-one-out) thresholds for one model.

    threshold_pass  = max held-out good score + margin
    threshold_unsure = threshold_pass + band
    Always "provisional" until enough approved items exist.
    """

    model_config = ConfigDict(extra="forbid")

    product_id: str
    model_version: str
    threshold_pass: SixDec
    threshold_unsure: SixDec
    status: ThresholdStatus = "provisional"
    n_samples: int = Field(ge=1)
    heldout_max: SixDec
    heldout_median: SixDec
    margin: SixDec
    band: SixDec
    computed_at: UtcTimestamp
    warning: str | None = None  # e.g. "samples nearly identical: thresholds are not meaningful"
    # C-067 (optional): how the thresholds were set. None = the C-051 held-out rule above.
    # "labelled_zero_escape": fitted on labelled good + defect calibration photos; then
    # n_samples / heldout_* describe the GOOD calibration photos (not seen in training).
    method: str | None = None
    n_defect: int | None = Field(default=None, ge=0)


class SampleFlag(BaseModel):
    """One concern about a setup sample, returned by vision.health_check(). The owner decides."""

    model_config = ConfigDict(extra="forbid")

    sample_id: str
    reason: Literal["outlier", "near_duplicate", "quality"]
    detail: str  # plain words for the owner: "looks different from the other samples"
    heldout_score: SixDec | None = None
    robust_z: SixDec | None = None  # how far above the group, in scaled MADs
    duplicate_of: str | None = None
