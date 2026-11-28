"""Owner dashboard shape. Owner: P2. P2 Task 10. Rates are six-decimal fractions."""

from __future__ import annotations

from pydantic import BaseModel

from .batch import BatchOut
from .dispatch import BatchFigures, DispatchOut


class OperatorStats(BaseModel):
    operator_id: str
    scans: int
    ai_fail_calls: int
    fail_overridden_to_pass: int
    fail_override_rate: str | None  # overridden FAIL calls / FAIL calls


class SecondOpinion(BaseModel):
    compared: int  # records where the operator called pass/fail before seeing the AI
    ai_failed_operator_passed: int  # "AI flagged N items you passed"
    disagreements: int


class DashboardOut(BaseModel):
    batch: BatchOut
    figures: BatchFigures
    yield_rate: str | None  # final PASS / scanned
    unsure_count: int
    override_count: int  # AI pass/fail verdicts changed by a person
    override_rate: str | None  # override_count / AI pass+fail verdicts
    operators: list[OperatorStats]
    second_opinion: SecondOpinion
    gate_failures: int | None  # rejected frames; None until P1 reports them
    dispatch: DispatchOut | None  # None when it cannot be computed yet (see notes)
    notes: list[str]
    generated_at: str
