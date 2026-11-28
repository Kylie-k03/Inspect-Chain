"""Rules engine: which action a buyer rule takes for one tapped defect. Owner: P2. P2 Task 6.

apply(rule_set, defect_type, severity_pct, item_defects) -> RuleResult

* Numbers are compared as Decimal, never as text ("10.000000" < "9.500000" as text) and
  never as float. severity_pct must be a six-decimal string.
* A defect type without a rule is FLAGGED (reason NO_RULE_FOR_TYPE), never silently accepted.
* A rule triggers when its area limit is exceeded, when its count limit is exceeded, or always
  when it has no limits at all ("tear: always reject", contract C-021). A severity exactly at
  the limit is within the limit.
* When the rule does not trigger the action is "accept".

reason values: NO_RULE_FOR_TYPE, NO_LIMITS, AREA_OVER_LIMIT, COUNT_OVER_LIMIT,
AREA_OVER_LIMIT+COUNT_OVER_LIMIT, WITHIN_LIMITS.
"""

from __future__ import annotations

import re
from decimal import Decimal

from ...core.errors import DomainError
from ...schemas.common import SIX_DEC_PATTERN
from ...schemas.rule_set import RuleResult, RuleSet

_SIX = re.compile(SIX_DEC_PATTERN)


def rule_id(defect_type: str, version: str) -> str:
    return f"R-{defect_type}-{version}"


def _six(value: object, name: str) -> Decimal:
    if not isinstance(value, str) or not _SIX.fullmatch(value):
        raise DomainError("BAD_SHAPE", f"{name} must be a six-decimal string like \"1.250000\"",
                          {name: repr(value)})
    return Decimal(value)


def apply(
    rule_set: RuleSet | None,
    defect_type: str,
    severity_pct: str,
    item_defects: list[str],
) -> RuleResult:
    if rule_set is None:
        raise DomainError("RULESET_MISSING", "no rule set pinned on this batch")
    severity = _six(severity_pct, "severity_pct")

    rule = rule_set.get(defect_type)
    if rule is None:
        return RuleResult(action="flag", rule_id=None, reason="NO_RULE_FOR_TYPE")
    rid = rule_id(defect_type, rule_set.version)

    if rule.max_area_pct is None and rule.max_count is None:
        return RuleResult(action=rule.action, rule_id=rid, reason="NO_LIMITS")

    reasons = []
    if rule.max_area_pct is not None and severity > Decimal(rule.max_area_pct):
        reasons.append("AREA_OVER_LIMIT")
    if rule.max_count is not None and item_defects.count(defect_type) + 1 > rule.max_count:
        reasons.append("COUNT_OVER_LIMIT")
    if reasons:
        return RuleResult(action=rule.action, rule_id=rid, reason="+".join(reasons))
    return RuleResult(action="accept", rule_id=rid, reason="WITHIN_LIMITS")


def final_verdict(action: str | None, operator_decision: str) -> str:
    """PROPOSED (contract C-011, not yet agreed): reject -> fail, accept -> pass,
    flag or no rule -> the operator's decision stands."""
    if operator_decision not in ("pass", "fail"):
        raise DomainError("BAD_SHAPE", "operator_decision must be pass or fail")
    return {"reject": "fail", "accept": "pass"}.get(action or "", operator_decision)
