"""Buyer rules, rule results and dispatch inputs (Section 3.2 and 3.3). Owner: P2.

Units: fields ending in _pct are percentages of the locked ROI ("2.000000" = 2%).
Rates (defect rate, coverage) are fractions ("0.050000" = 5%).
Numbers are compared with Decimal, never as text and never as float.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .common import RuleAction, Sha256Hex, SixDec


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    defect_type: str  # "stain", "tear", "scratch", "crease"
    action: RuleAction
    max_area_pct: SixDec | None  # "2.000000", percent of the locked ROI
    max_count: Annotated[int, Field(ge=0)] | None
    source: Literal["buyer", "owner_confirmed"]


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: str
    provenance: Literal["buyer", "unit"]
    source_sha256: Sha256Hex
    rules: list[Rule]

    @model_validator(mode="after")
    def _one_rule_per_type(self) -> "RuleSet":
        types = [r.defect_type for r in self.rules]
        if len(types) != len(set(types)):
            raise ValueError("a rule set has at most one rule per defect_type")
        return self

    def get(self, defect_type: str) -> Rule | None:
        return next((r for r in self.rules if r.defect_type == defect_type), None)


class RuleResult(BaseModel):
    """Returned by rules.apply(). Unknown defect types give action="flag",
    reason="NO_RULE_FOR_TYPE": a type is never silently accepted."""

    model_config = ConfigDict(extra="forbid")

    action: RuleAction
    rule_id: str | None  # "R-stain-v3"
    reason: str | None = None


DispatchDecision = Literal["ready", "hold", "re_inspect"]


class BuyerLimits(BaseModel):
    """Dispatch limits entered by the owner from the buyer's requirements."""

    model_config = ConfigDict(extra="forbid")

    max_defect_rate: SixDec  # fraction, "0.050000" = 5%
    min_coverage: SixDec  # fraction, "1.000000" = every item


class DispatchStats(BaseModel):
    """Input to rules.dispatch_decision(). Counts come from final verdicts. C-008."""

    model_config = ConfigDict(extra="forbid")

    batch_size: int = Field(ge=0)
    scanned: int = Field(ge=0)
    final_fail: int = Field(ge=0)
    unresolved_unsure: int = Field(ge=0)  # includes pending scans
    flagged: int = Field(ge=0)  # records whose rule_result is "flag"
    blocking_flags: list[str] = []  # e.g. "capture quality below minimum"
