"""Report manifest: every number printed in the audit report. Owner: P3 (P3 Task 1).

The manifest is hashed and signed by P2 (covers.manifest), so:
  * no floats anywhere: counts are ints, scores / rates / percentages are six-decimal strings
  * rates (coverage, defect_rate) are fractions, "0.100000" = 10%
  * field names follow scripts/seed_demo.py demo_manifest() and the fields the verifier
    recomputes from the records (services/trust/bundle_verify.COUNT_FIELDS, contract C-043)

Only batch_id, generator and flags are required. Everything else is optional because the Day 1
stub (services/report/stub.py) computes no numbers and must not claim any. Use
manifest_dict() to serialise: fields that were never set are left out, because the verifier
compares every count field that is PRESENT with its own recount.

Open contract questions this file does not decide: C-012 (shipped_scores stays optional),
C-033 (defect_mix keys are plain strings), C-043 (how unsure_resolved is counted).
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .common import Sha256Hex, SixDec, ThresholdStatus
from .rule_set import BuyerLimits, DispatchDecision

Count = Annotated[int, Field(ge=0, le=2**53 - 1)]
FlagCode = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,63}$")]


class ManifestFlag(BaseModel):
    """One audit flag, e.g. {"code": "DUPLICATE_IMAGE", "count": 3}. The verifier page shows
    "Audit: N flags" from this list (R-14)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    code: FlagCode
    count: Count


class DispatchBlock(BaseModel):
    """The dispatch decision as computed by services/rules/dispatch.py (R-11)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    decision: DispatchDecision
    reasons: list[str]


class ShippedScores(BaseModel):
    """Final-PASS score summary for the buyer re-scan (C-012, still proposed)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    count: Count
    median: SixDec | None
    p95: SixDec | None


class RescanParams(BaseModel):
    """The buyer re-scan test's parameters, fixed when the batch is signed (R-31, C-012): a
    later settings change cannot change the outcome of a re-scan against this batch."""

    model_config = ConfigDict(extra="forbid", strict=True)

    p0: SixDec  # expected FAIL rate of shipped goods
    alpha: SixDec  # significance level


class ReportManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)

    # identity: always present
    batch_id: str = Field(min_length=1, max_length=64)
    generator: str = Field(min_length=1, max_length=200)  # which code built this manifest
    flags: list[ManifestFlag]

    seeded: bool | None = None
    lot_id: str | None = None
    product_id: str | None = None

    # counts (ints) and rates (six-decimal fractions), from final verdicts
    batch_size: Count | None = None
    scanned: Count | None = None
    coverage: SixDec | None = None
    pass_: Count | None = Field(default=None, alias="pass")
    fail: Count | None = None
    unsure_resolved: Count | None = None
    overrides: Count | None = None
    defect_rate: SixDec | None = None
    defect_mix: dict[str, Count] | None = None

    # what the batch pinned
    threshold_pass: SixDec | None = None
    threshold_unsure: SixDec | None = None
    threshold_status: ThresholdStatus | None = None
    model_version: str | None = None
    rule_set_version: str | None = None
    rules_sha256: Sha256Hex | None = None
    buyer_limits: BuyerLimits | None = None

    dispatch: DispatchBlock | None = None
    shipped_scores: ShippedScores | None = None
    rescan: RescanParams | None = None


def manifest_dict(manifest: ReportManifest) -> dict[str, Any]:
    """The JSON object that gets hashed: wire names ("pass"), unset fields left out."""
    return manifest.model_dump(mode="json", by_alias=True, exclude_unset=True)


def rescan_parameters(manifest: dict[str, Any] | None, settings: Any) -> tuple[str, str]:
    """(p0, alpha) for a re-scan of a signed batch: the values signed in its manifest (R-31),
    or, for a batch signed before they were recorded, the current RESCAN_P0 / RESCAN_ALPHA."""
    pinned = (manifest or {}).get("rescan")
    if pinned:
        p = RescanParams.model_validate(pinned)
        return p.p0, p.alpha
    return settings.RESCAN_P0, settings.RESCAN_ALPHA
