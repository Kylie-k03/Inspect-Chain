"""Rules API request/response shapes. Owner: P2. P2 Task 6.

The hashed contract is RuleSet / Rule in rule_set.py. These wrap it for the HTTP API and add
workflow state (confirmations) that is deliberately NOT part of the hash.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .common import RuleAction, Sha256Hex, SixDec

DefectType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,31}$")]
"""Lower-case identifier: "stain", "tear", "edge_scratch"."""


class RuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    defect_type: DefectType
    action: RuleAction
    max_area_pct: SixDec | None = None  # % of the locked ROI
    max_count: Annotated[int, Field(ge=1)] | None = None
    source: Literal["buyer", "owner_confirmed"] = "buyer"


class RuleSetCreate(BaseModel):
    """A new version. Send the buyer's spec text (hashed by the server) OR its sha256."""

    model_config = ConfigDict(extra="forbid")

    provenance: Literal["buyer", "unit"]
    source_text: str | None = Field(default=None, max_length=200_000)
    source_sha256: Sha256Hex | None = None
    rules: list[RuleIn] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _check(self) -> "RuleSetCreate":
        if (self.source_text is None) == (self.source_sha256 is None):
            raise ValueError("send exactly one of source_text or source_sha256")
        types = [r.defect_type for r in self.rules]
        if len(types) != len(set(types)):
            raise ValueError("at most one rule per defect_type")
        return self


class RuleOut(BaseModel):
    rule_id: str  # "R-stain-v3"
    defect_type: str
    action: RuleAction
    max_area_pct: str | None
    max_count: int | None
    source: str
    confirmed: bool


class RuleSetOut(BaseModel):
    rule_set_id: str
    product_id: str
    version: str
    status: Literal["draft", "active", "retired"]
    provenance: Literal["buyer", "unit"]
    source_sha256: str
    sha256: str  # sha256(canonical(RuleSet)): printed on every report, signed via the batch
    rules: list[RuleOut]
    all_confirmed: bool
    created_at: str
    activated_at: str | None


LimitKind = Literal["worst_acceptable", "least_unacceptable"]


class LimitSampleOut(BaseModel):
    limit_id: str
    product_id: str
    defect_type: str
    kind: LimitKind
    image_sha256: str
    score: str
    area_pct: str
    model_version: str
    created_at: str
    stale: bool | None  # True when the product's model changed since scoring; None = unknown
    agrees_with_rule: bool | None  # area on the expected side of the active rule's limit
