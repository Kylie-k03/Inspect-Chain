"""Rules service interface (Section 3.3). Provider: P2. Switch: USE_STUBS_RULES.

Call these functions, never stub.py or impl.py directly.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...core.switch import resolve

if TYPE_CHECKING:
    from ...schemas.rule_set import (
        BuyerLimits,
        DispatchDecision,
        DispatchStats,
        RuleResult,
        RuleSet,
    )


def apply(
    rule_set: "RuleSet | None",
    defect_type: str,
    severity_pct: str,
    item_defects: list[str],
) -> "RuleResult":
    """Apply the buyer rule for `defect_type`. Never silently accepts an unknown type.

    severity_pct is a six-decimal string (% of ROI). item_defects lists defect types already
    recorded on this item, for max_count rules.
    """
    return resolve("rules", "apply")(rule_set, defect_type, severity_pct, item_defects)


def pinned_rule_set(batch_id: str) -> "RuleSet | None":
    """The rule set the batch pinned at creation, hash-checked. Pass it to apply().
    PROPOSED addition (contract C-031); P1's decision route needs it."""
    return resolve("rules", "pinned_rule_set")(batch_id)


def dispatch_decision(
    stats: "DispatchStats", limits: "BuyerLimits"
) -> "tuple[DispatchDecision, list[str]]":
    """Return ("ready" | "hold" | "re_inspect", reasons with numbers)."""
    return resolve("rules", "dispatch_decision")(stats, limits)
