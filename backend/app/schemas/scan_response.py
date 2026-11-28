"""Scan API response shapes (Section 3.4). P1 owns the route, P2 owns these schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import RuleAction, Sha256Hex, SixDec, ThresholdStatus


class ThresholdInfo(BaseModel):
    """`pass` is a Python keyword, so the field is `pass_` with the JSON name "pass".

    FastAPI serialises response models by alias, so clients see "pass". In Python code use
    ThresholdInfo(pass_=...) and model_dump(by_alias=True).
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    pass_: SixDec = Field(alias="pass")
    unsure: SixDec
    status: ThresholdStatus


class ScanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    serial_id: str | None  # None for a rejected frame (nothing was recorded)
    verdict: Literal["pass", "unsure", "fail", "rejected_frame"]
    score: SixDec | None
    threshold: ThresholdInfo | None
    heatmap_url: str | None
    messages: list[str]  # filled when verdict is rejected_frame
    next: Literal["none", "choose_defect_type", "decide_unsure"]


class RuleResultBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str | None
    action: RuleAction


class DecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_hash: Sha256Hex
    rule_result: RuleResultBrief | None  # None when no rule applies (e.g. final PASS)
