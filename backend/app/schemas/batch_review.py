"""BatchReview: output of the Batch Review Agent. Owner: P3 (P3 Task 5).

Returned by agents.review(batch_id) (contract 3.3). Advisory only: it is not covered by the
signature (C-017). The dispatch decision computed in code always wins; the agent's own
recommendation is kept beside it so both can be shown.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .rule_set import DispatchDecision

ReviewSource = Literal["lyzr", "template", "cached", "stub"]


class ReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")  # e.g. "HIGH_OVERRIDE_RATE"
    detail: str
    tool: str | None  # the read-only tool whose output supports this finding


class BatchReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    batch_id: str = Field(min_length=1, max_length=64)
    source: ReviewSource  # who wrote the text: Lyzr, the template fallback, a cached reply, the stub
    summary: str
    findings: list[ReviewFinding]
    agent_recommendation: DispatchDecision | None  # what the agent suggested (None: template/stub)
    dispatch_decision: DispatchDecision  # computed by services/rules/dispatch.py
    recommendation: DispatchDecision  # what is shown: always equal to dispatch_decision

    @model_validator(mode="after")
    def _dispatch_wins(self) -> "BatchReview":
        if self.recommendation != self.dispatch_decision:
            raise ValueError("recommendation must equal the dispatch decision (dispatch wins)")
        return self
