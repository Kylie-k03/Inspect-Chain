"""Dispatch decision and AQL block shapes. Owner: P2. P2 Task 7.

All numbers are strings (six decimals) or integers. Rates are fractions ("0.067000" = 6.7%).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .common import SixDec
from .rule_set import BuyerLimits, DispatchDecision

DefectClass = Literal["critical", "major", "minor"]
_DefectType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,31}$")]


# ---- AQL plan file (data/aql_plan.json), supplied by the buyer ---------------------------------

class AqlClassLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    aql: str = Field(min_length=1, max_length=16)  # the buyer's AQL value, as written in the plan
    accept: int = Field(ge=0)  # Ac
    reject: int = Field(ge=1)  # Re

    @model_validator(mode="after")
    def _order(self) -> "AqlClassLimits":
        if self.reject <= self.accept:
            raise ValueError("reject number must be greater than accept number")
        return self


class AqlRow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    lot_min: int = Field(ge=1)
    lot_max: int = Field(ge=1)
    sample_size: int = Field(ge=1)
    classes: dict[DefectClass, AqlClassLimits]

    @model_validator(mode="after")
    def _range(self) -> "AqlRow":
        if self.lot_max < self.lot_min:
            raise ValueError("lot_max must be >= lot_min")
        return self


class AqlPlan(BaseModel):
    """Copied from the buyer's own plan or a LICENSED copy of ISO 2859-1 / ANSI Z1.4.
    Never reconstructed from memory: `source` says where every number came from."""

    model_config = ConfigDict(extra="forbid", strict=True)

    source: str = Field(min_length=3)
    inspection_level: str = Field(min_length=1)
    defect_classes: dict[_DefectType, DefectClass]  # defect type -> class
    rows: list[AqlRow] = Field(min_length=1)

    @model_validator(mode="after")
    def _no_overlap(self) -> "AqlPlan":
        spans = sorted((r.lot_min, r.lot_max) for r in self.rows)
        for (_, a_max), (b_min, _) in zip(spans, spans[1:]):
            if b_min <= a_max:
                raise ValueError("lot-size ranges in rows overlap")
        return self


# ---- outputs --------------------------------------------------------------------------------

class AqlClassResult(BaseModel):
    defect_class: DefectClass
    aql: str
    accept: int
    reject: int
    found: int
    meets: bool


class AqlOut(BaseModel):
    status: Literal["ok", "not_configured", "invalid_plan", "lot_not_covered"]
    message: str
    source: str | None = None
    inspection_level: str | None = None
    lot_size: int | None = None
    sample_size: int | None = None
    full_inspection: bool | None = None  # every item scanned: the block is an optional comparison
    classes: list[AqlClassResult] = []
    unclassified_found: int = 0  # FAIL items whose defect type the plan does not classify
    meets: bool | None = None  # None unless status == "ok"


class BatchFigures(BaseModel):
    batch_size: int
    scanned: int
    coverage: SixDec
    final_pass: int
    final_fail: int
    defect_rate: SixDec | None  # None when nothing was scanned
    unresolved_unsure: int
    flagged: int
    blocking_flags: list[str]


class DispatchOut(BaseModel):
    batch_id: str
    decision: DispatchDecision
    reasons: list[str]
    figures: BatchFigures
    limits: BuyerLimits | None
    aql: AqlOut
