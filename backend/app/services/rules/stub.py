"""Deterministic stub of the rules service. Owner: P2.

apply(): accepts any defect type that has a rule, flags any type that does not (the contract
says an unknown type is never silently accepted, so even the stub keeps that promise).
dispatch_decision(): always "ready" with no reasons, unless the batch is empty.
"""

from __future__ import annotations

from ...core.errors import DomainError
from ...schemas.rule_set import (
    BuyerLimits,
    DispatchDecision,
    DispatchStats,
    Rule,
    RuleResult,
    RuleSet,
)


def apply(
    rule_set: RuleSet | None,
    defect_type: str,
    severity_pct: str,
    item_defects: list[str],
) -> RuleResult:
    if rule_set is None:
        raise DomainError("RULESET_MISSING", "no rule set pinned on this batch")
    rule = rule_set.get(defect_type)
    if rule is None:
        return RuleResult(action="flag", rule_id=None, reason="NO_RULE_FOR_TYPE")
    return RuleResult(action="accept", rule_id=f"R-{defect_type}-{rule_set.version}", reason="STUB")


STUB_RULE_SET = RuleSet(
    version="stub-v1", provenance="buyer", source_sha256="0" * 64,
    rules=[Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None,
                source="buyer"),
           Rule(defect_type="tear", action="reject", max_area_pct=None, max_count=None,
                source="buyer")],
)


def pinned_rule_set(batch_id: str) -> RuleSet | None:
    return STUB_RULE_SET


def dispatch_decision(
    stats: DispatchStats, limits: BuyerLimits
) -> tuple[DispatchDecision, list[str]]:
    if stats.batch_size == 0:
        raise DomainError("EMPTY_BATCH", "batch size is zero")
    return "ready", []
