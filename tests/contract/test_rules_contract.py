"""Contract tests for the rules service. The SAME tests run against stub.py and impl.py."""

from __future__ import annotations

import importlib

import pytest

from backend.app.core.errors import DomainError
from backend.app.schemas.rule_set import (
    BuyerLimits,
    DispatchStats,
    Rule,
    RuleResult,
    RuleSet,
)
from tests.fixtures import sha

RULES = RuleSet(
    version="v3",
    provenance="buyer",
    source_sha256=sha("buyer spec v3"),
    rules=[
        Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None,
             source="buyer"),
        Rule(defect_type="tear", action="reject", max_area_pct=None, max_count=None,
             source="buyer"),
    ],
)
LIMITS = BuyerLimits(max_defect_rate="0.050000", min_coverage="1.000000")


@pytest.fixture(params=["stub", "impl"])
def rules(request):
    name = f"backend.app.services.rules.{request.param}"
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            pytest.skip(f"{name} not shipped yet")
        raise


def test_known_type_returns_rule_result(rules):
    r = rules.apply(RULES, "stain", "1.000000", [])
    assert isinstance(r, RuleResult)
    assert r.action in ("reject", "flag", "accept")


def test_unknown_type_is_flagged_never_accepted(rules):
    r = rules.apply(RULES, "crease", "0.500000", [])
    assert r.action == "flag" and r.reason == "NO_RULE_FOR_TYPE"


def test_rule_with_no_limits_always_triggers(rules):
    r = rules.apply(RULES, "tear", "0.000000", [])
    if r.reason == "STUB":
        pytest.skip("the stub accepts every known type")
    assert r.action == "reject" and r.rule_id == "R-tear-v3"


def test_missing_rule_set_raises(rules):
    with pytest.raises(DomainError) as e:
        rules.apply(None, "stain", "1.000000", [])
    assert e.value.code.value == "RULESET_MISSING"


def _needs_dispatch(rules):
    if not hasattr(rules, "dispatch_decision"):
        pytest.skip("dispatch_decision ships in P2 Task 7")


def test_dispatch_returns_decision_and_reasons(rules):
    _needs_dispatch(rules)
    stats = DispatchStats(batch_size=100, scanned=100, final_fail=2, unresolved_unsure=0,
                          flagged=0)
    decision, reasons = rules.dispatch_decision(stats, LIMITS)
    assert decision in ("ready", "hold", "re_inspect")
    assert isinstance(reasons, list) and all(isinstance(x, str) for x in reasons)


def test_dispatch_empty_batch_raises(rules):
    _needs_dispatch(rules)
    stats = DispatchStats(batch_size=0, scanned=0, final_fail=0, unresolved_unsure=0, flagged=0)
    with pytest.raises(DomainError) as e:
        rules.dispatch_decision(stats, LIMITS)
    assert e.value.code.value == "EMPTY_BATCH"
