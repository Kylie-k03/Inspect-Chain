"""Detection contracts. OWNER: P1.

Drafted by P2 on Day 1 from Section 3.2 so stubs can be written against it. P1 reviews it
and owns it from then on. P1 still has to define Thresholds (returned by calibrate()) and
SampleFlag (returned by health_check()); see the Requests section of CONTEXT.md.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from .common import CheckResult, SixDec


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
