"""RescanResult: outcome of the buyer's small-sample re-scan. Owner: P3 (P3 Task 8).

Returned by rescan.compare() (contract 3.3). Three honest outcomes:
  consistent | inconsistent | inconclusive (with a reason)
Probabilities, rates and scores are six-decimal strings; counts are ints. Every result carries
the fixed label "small-sample check": the screen must never present it as proof.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import SixDec

Count = Annotated[int, Field(ge=0, le=2**53 - 1)]
RescanOutcome = Literal["consistent", "inconsistent", "inconclusive"]
InconclusiveReason = Literal["too_few_items", "model_mismatch", "conditions_differ"]


class RescanResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    batch_id: str = Field(min_length=1, max_length=64)
    label: Literal["small-sample check"] = "small-sample check"
    outcome: RescanOutcome
    reason: InconclusiveReason | None  # set exactly when outcome is inconclusive

    items_scanned: Count  # counted items, after exclusions
    items_excluded: Count  # marked by the buyer as damaged in transit
    fail_count: Count  # k: re-scan FAIL verdicts
    shifted_count: Count | None  # m: scores above shipped_p95 (stretch: score-shift check)

    p_fail: SixDec | None  # binomial tail probabilities; "1.000000" when k = 0
    p_shift: SixDec | None
    alpha: SixDec
    p0: SixDec
    shipped_p95: SixDec | None  # from final-PASS scores in the bundle, never all scans

    model_version: str  # model used for the re-scan
    bundle_model_version: str  # model recorded in the bundle
    condition_warnings: list[str]  # e.g. buyer camera differs from the recorded one

    @model_validator(mode="after")
    def _consistent(self) -> "RescanResult":
        if (self.outcome == "inconclusive") != (self.reason is not None):
            raise ValueError("reason is required for inconclusive and only for inconclusive")
        if self.fail_count > self.items_scanned:
            raise ValueError("fail_count cannot exceed items_scanned")
        if self.shifted_count is not None and self.shifted_count > self.items_scanned:
            raise ValueError("shifted_count cannot exceed items_scanned")
        return self
