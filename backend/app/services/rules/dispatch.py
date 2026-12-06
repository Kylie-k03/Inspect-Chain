"""Dispatch decision: Ready, Hold or Re-inspect, with the numbers behind it. Owner: P2. Task 7.

dispatch_decision(stats, limits) -> (decision, reasons)          contract 3.3
decide(batch, records, pending=0) -> Decided                    no caller needed (R-25)
for_batch(who, batch_id) -> DispatchOut                         API, tenancy-checked

Every reason is collected and the decision is the most serious one:
  re_inspect  nothing scanned, or coverage below the buyer's minimum
  hold        defect rate above the limit, unresolved UNSURE / pending scans, items flagged by
              a buyer rule, blocking integrity flags (lot card mismatch, a photo reused for
              another scan (R-21), another model or thresholds), or more scans than items
  ready       none of the above
Equal to a limit is within it. Counts come from FINAL verdicts only (stats_from_records), so an
UNSURE item is counted once, as the operator decided it.

The owner may still sign against Hold; the decision and its reasons stay on the record.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from ...core.errors import DomainError
from ...core.rbac import Principal, get_or_404
from ...db.models_core import Batch
from ...db.session import SessionLocal
from ...schemas.common import fmt6
from ...schemas.dispatch import BatchFigures, DispatchOut
from ...schemas.rule_set import BuyerLimits, DispatchDecision, DispatchStats
from .. import vision
from ..trust.append import records_for_batch
from .aql import aql_result


def pct(fraction: Decimal) -> str:
    """Decimal fraction -> "6.7%" (one decimal, banker's rounding)."""
    return f"{(fraction * 100).quantize(Decimal('0.1'), rounding=ROUND_HALF_EVEN)}%"


def dispatch_decision(stats: DispatchStats, limits: BuyerLimits) -> tuple[DispatchDecision, list[str]]:
    if stats.batch_size == 0:
        raise DomainError("EMPTY_BATCH", "batch size is zero: coverage cannot be computed")

    re_inspect: list[str] = []
    hold: list[str] = []

    coverage = Decimal(stats.scanned) / Decimal(stats.batch_size)
    min_cov = Decimal(limits.min_coverage)
    if stats.scanned == 0:
        re_inspect.append(f"no items scanned (batch of {stats.batch_size})")
    elif coverage < min_cov:
        re_inspect.append(f"coverage {pct(coverage)} ({stats.scanned} of {stats.batch_size}) "
                          f"below minimum {pct(min_cov)}")

    if stats.scanned > 0:
        rate = Decimal(stats.final_fail) / Decimal(stats.scanned)
        max_rate = Decimal(limits.max_defect_rate)
        if rate > max_rate:
            hold.append(f"defect rate {pct(rate)} ({stats.final_fail} of {stats.scanned}) "
                        f"above limit {pct(max_rate)}")
    if stats.scanned > stats.batch_size:
        hold.append(f"{stats.scanned} scans for a batch of {stats.batch_size} items")
    if stats.unresolved_unsure:
        hold.append(f"{stats.unresolved_unsure} unresolved UNSURE or pending scan(s)")
    if stats.flagged:
        hold.append(f"{stats.flagged} item(s) flagged by buyer rules for review")
    hold.extend(f"blocking: {flag}" for flag in stats.blocking_flags)

    if re_inspect:
        return "re_inspect", re_inspect + hold
    if hold:
        return "hold", hold
    return "ready", []


def stats_from_records(
    records: list[dict[str, Any]],
    batch_size: int,
    pending: int = 0,
    pinned_model_version: str | None = None,
    pinned_thresholds: tuple[str, str] | None = None,
) -> tuple[DispatchStats, BatchFigures]:
    """Batch statistics from FINAL verdicts, plus integrity flags that block a Ready decision."""
    final_fail = sum(r["final_verdict"] == "fail" for r in records)
    final_pass = sum(r["final_verdict"] == "pass" for r in records)
    flagged = sum(r.get("rule_result") == "flag" for r in records)

    blocking: list[str] = []
    mismatch = sum(r.get("lot_card_match") is False for r in records)
    if mismatch:
        blocking.append(f"{mismatch} scan(s) show a different lot card")
    # R-21: a photo sent for two items means one item may never have been looked at
    photos = Counter(r.get("image_sha256_full") for r in records)
    repeated = sum(n - 1 for sha, n in photos.items() if sha and n > 1)
    if repeated:
        blocking.append(f"{repeated} scan(s) reuse the photo of another scan")
    if pinned_model_version is not None:
        other = sum(r.get("model_version") != pinned_model_version for r in records)
        if other:
            blocking.append(f"{other} scan(s) used a model other than the batch's pinned "
                            f"{pinned_model_version}")
    if pinned_thresholds is not None:
        other = sum((r.get("threshold_pass"), r.get("threshold_unsure")) != pinned_thresholds
                    for r in records)
        if other:
            blocking.append(f"{other} scan(s) used thresholds other than the batch's pinned ones")

    scanned = len(records)
    stats = DispatchStats(batch_size=batch_size, scanned=scanned, final_fail=final_fail,
                          unresolved_unsure=pending, flagged=flagged, blocking_flags=blocking)
    figures = BatchFigures(
        batch_size=batch_size, scanned=scanned,
        coverage=fmt6(Decimal(scanned) / Decimal(batch_size)) if batch_size else fmt6(0),
        final_pass=final_pass, final_fail=final_fail,
        defect_rate=fmt6(Decimal(final_fail) / Decimal(scanned)) if scanned else None,
        unresolved_unsure=pending, flagged=flagged, blocking_flags=blocking,
    )
    return stats, figures


NO_LIMITS_REASON = "buyer dispatch limits are not set on this batch"


@dataclass(frozen=True)
class Decided:
    decision: DispatchDecision
    reasons: list[str]
    figures: BatchFigures
    limits: BuyerLimits | None


def decide(batch: Batch, records: list[dict[str, Any]], pending: int = 0) -> Decided:
    """The dispatch decision of `batch` from its records (R-25). Pure: no caller, no database,
    so the report manifest can use it inside the signing transaction. A batch without buyer
    limits is always HOLD with NO_LIMITS_REASON."""
    stats, figures = stats_from_records(
        records, batch.size, pending, batch.model_version,
        (batch.threshold_pass, batch.threshold_unsure) if batch.threshold_pass else None)
    limits = BuyerLimits.model_validate_json(batch.buyer_limits_json) \
        if batch.buyer_limits_json else None
    if limits is None:
        return Decided("hold", [NO_LIMITS_REASON], figures, None)
    decision, reasons = dispatch_decision(stats, limits)
    return Decided(decision, reasons, figures, limits)


def for_batch(who: Principal, batch_id: str) -> DispatchOut:
    """The dispatch decision of one batch, with figures, limits and the AQL block."""
    with SessionLocal() as s:
        batch = get_or_404(s, Batch, batch_id, who)
        records = records_for_batch(batch_id, s)
    # pending scans can only exist while the batch is open: completion refuses them
    pending = len(vision.pending_scans(batch_id)) if batch.status == "open" else 0
    d = decide(batch, records, pending)
    return DispatchOut(batch_id=batch_id, decision=d.decision, reasons=d.reasons, figures=d.figures,
                       limits=d.limits, aql=aql_result(batch.size, records))
