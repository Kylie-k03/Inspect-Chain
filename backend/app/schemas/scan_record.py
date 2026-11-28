"""The evidence record: one per scan, hashed into the batch chain. Owner: P2.

Two shapes:
  * ScanRecordDraft: what the scan route (P1) builds and passes to trust.append_record().
  * ScanRecord: the stored record. trust.append_record() adds `timestamp` (server time) and
    `prev_record_hash` (the chain link) inside its transaction. See contract log C-005.

How a record is hashed: sha256(canonical(record.model_dump(mode="json"))). Every key is
always present (nulls included); never use exclude_none for hashing.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from .common import (
    AiVerdict,
    CheckResult,
    FinalVerdict,
    RuleAction,
    Sha256Hex,
    SixDec,
    UtcTimestamp,
)


class HumanOverride(BaseModel):
    """Operator decision on an UNSURE item (or an override of the AI verdict)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    operator_id: str
    decision: FinalVerdict
    reason: str


class ScanRecordDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    serial_id: str  # "B014-0057"
    batch_id: str  # "B-014"
    operator_id: str  # "op3"

    image_sha256_full: Sha256Hex  # full-resolution bytes, hashed before any decode or resize
    image_sha256_inference_input: Sha256Hex

    detector_score: SixDec
    threshold_pass: SixDec  # pinned on the batch at creation
    threshold_unsure: SixDec
    model_version: str  # pinned on the batch at creation

    ai_verdict: AiVerdict
    human_override: HumanOverride | None
    second_opinion: FinalVerdict | None  # operator's own call, saved before the AI verdict

    defect_type: str | None  # operator tap: "stain", "tear", "scratch", "crease"
    severity_pct: SixDec  # defect area as % of the locked ROI
    rule_id: str | None  # "R-stain-v3"
    rule_result: RuleAction | None

    lighting_score: SixDec
    glare_masked_pct: SixDec
    gate_results: dict[str, CheckResult]  # {"sharpness": "pass", ...}

    lot_card_match: bool | None  # None when the card could not be read (never guess False)
    camera_id: str
    final_verdict: FinalVerdict  # after any human decision; all counts use this


class ScanRecord(ScanRecordDraft):
    timestamp: UtcTimestamp  # server time, set by trust.append_record()
    prev_record_hash: Sha256Hex  # "0" * 64 for the first record of a batch


ScanSource = Literal["live_camera"]
