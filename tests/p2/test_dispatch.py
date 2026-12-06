"""Dispatch decision and AQL block. P2 Task 7."""

from __future__ import annotations

import json

import pytest

from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.schemas.rule_set import BuyerLimits, DispatchStats
from backend.app.services import vision
from backend.app.services.rules import aql
from backend.app.services.rules.dispatch import dispatch_decision, pct, stats_from_records
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from tests.fixtures import draft, sha

LIMITS = BuyerLimits(max_defect_rate="0.050000", min_coverage="1.000000")


def _stats(**kw) -> DispatchStats:
    base = dict(batch_size=100, scanned=100, final_fail=2, unresolved_unsure=0, flagged=0,
                blocking_flags=[])
    return DispatchStats(**{**base, **kw})


# ---- dispatch_decision --------------------------------------------------------------------

def test_ready_when_everything_is_within_limits():
    assert dispatch_decision(_stats(), LIMITS) == ("ready", [])


def test_limits_are_inclusive():
    assert dispatch_decision(_stats(final_fail=5), LIMITS)[0] == "ready"  # exactly 5%
    assert dispatch_decision(_stats(final_fail=6), LIMITS)[0] == "hold"


@pytest.mark.parametrize("kw, decision, phrase", [
    ({"final_fail": 7}, "hold", "defect rate 7.0% (7 of 100) above limit 5.0%"),
    ({"unresolved_unsure": 3}, "hold", "3 unresolved UNSURE or pending scan(s)"),
    ({"flagged": 2}, "hold", "2 item(s) flagged by buyer rules for review"),
    ({"blocking_flags": ["1 scan(s) show a different lot card"]}, "hold",
     "blocking: 1 scan(s) show a different lot card"),
    ({"scanned": 35}, "re_inspect", "coverage 35.0% (35 of 100) below minimum 100.0%"),
    ({"scanned": 0, "final_fail": 0}, "re_inspect", "no items scanned (batch of 100)"),
    ({"scanned": 104}, "hold", "104 scans for a batch of 100 items"),
])
def test_each_reason_with_its_numbers(kw, decision, phrase):
    d, reasons = dispatch_decision(_stats(**kw), LIMITS)
    assert d == decision and phrase in reasons


def test_all_reasons_are_reported_and_the_worst_decision_wins():
    d, reasons = dispatch_decision(_stats(scanned=40, final_fail=10, flagged=1), LIMITS)
    assert d == "re_inspect"
    assert reasons[0].startswith("coverage") and len(reasons) == 3


def test_blocking_flags_never_give_ready():
    d, _ = dispatch_decision(_stats(final_fail=0, blocking_flags=["x"]), LIMITS)
    assert d == "hold"


def test_empty_batch_raises():
    with pytest.raises(DomainError) as e:
        dispatch_decision(_stats(batch_size=0, scanned=0, final_fail=0), LIMITS)
    assert e.value.code.value == "EMPTY_BATCH"


def test_rates_use_exact_decimals():
    # 1 of 3 = 33.333...% must not be rounded below the limit before comparing
    lim = BuyerLimits(max_defect_rate="0.333333", min_coverage="0.000000")
    d, reasons = dispatch_decision(_stats(batch_size=3, scanned=3, final_fail=1), lim)
    assert d == "hold" and "33.3%" in reasons[0]
    assert pct(__import__("decimal").Decimal("0.0665")) == "6.6%"  # banker's rounding


# ---- statistics from records --------------------------------------------------------------

def _rec(final, ai="pass", **kw):
    return draft(final_verdict=final, ai_verdict=ai, **kw)


def test_stats_use_final_verdicts_only():
    records = [
        _rec("pass"),
        _rec("pass", ai="unsure", human_override={"operator_id": "op1", "decision": "pass",
                                                   "reason": "ok"}),
        _rec("fail", ai="unsure", human_override={"operator_id": "op1", "decision": "fail",
                                                   "reason": "x"}),
        _rec("pass", ai="fail", human_override={"operator_id": "op3", "decision": "pass",
                                                 "reason": "y"}),
        _rec("fail", ai="fail", rule_result="flag"),
    ]
    stats, fig = stats_from_records(records, batch_size=5)
    assert (stats.final_fail, fig.final_pass, stats.flagged) == (2, 3, 1)
    assert fig.defect_rate == "0.400000" and fig.coverage == "1.000000"


def test_integrity_flags():
    records = [_rec("pass", lot_card_match=False), _rec("pass", lot_card_match=None),
               _rec("pass", model_version="pm-9"), _rec("pass", threshold_pass="0.300000")]
    stats, _ = stats_from_records(records, 4, pinned_model_version="pm-3",
                                  pinned_thresholds=("0.410000", "0.550000"))
    flags = " | ".join(stats.blocking_flags)
    assert "1 scan(s) show a different lot card" in flags  # unreadable (None) is not blocking
    assert "pinned pm-3" in flags and "thresholds" in flags


def test_nothing_scanned_has_no_defect_rate():
    _, fig = stats_from_records([], 10)
    assert fig.defect_rate is None and fig.coverage == "0.000000"


# ---- the endpoint: three batches, three decisions -----------------------------------------

def _batch_with(batch_id, size, finals, limits=LIMITS):
    testing.make_open_batch(batch_id, unit_id="U-A", product_id="P-A", size=size)
    from backend.app.db.models_core import Batch
    from backend.app.db.session import WriteSession
    with WriteSession.begin() as s:
        b = s.get(Batch, batch_id)
        b.buyer_limits_json = limits.model_dump_json() if limits else None
        b.model_version, b.threshold_pass, b.threshold_unsure = "pm-3", "0.410000", "0.550000"
    for i, final in enumerate(finals):
        append_record(batch_id, draft(batch_id=batch_id, serial_id=f"{batch_id}-{i:04d}",
                                      image_sha256_full=sha(f"photo-{batch_id}-{i}"),  # one photo per item
                                      final_verdict=final), f"idem-{batch_id}-{i}")


@pytest.fixture
def no_pending(monkeypatch):
    monkeypatch.setattr(vision, "pending_scans", lambda batch_id: [])


def test_three_batches_three_decisions(world, no_pending):
    _batch_with("B-READY", 4, ["pass"] * 4)
    _batch_with("B-HOLD", 4, ["pass", "pass", "pass", "fail"])
    _batch_with("B-REINSPECT", 10, ["pass"] * 4)
    got = {}
    for bid in ("B-READY", "B-HOLD", "B-REINSPECT"):
        r = world.client.get(f"/batches/{bid}/dispatch", headers=world.auth("A_owner"))
        assert r.status_code == 200, r.text
        got[bid] = r.json()
    assert got["B-READY"]["decision"] == "ready" and got["B-READY"]["reasons"] == []
    assert got["B-HOLD"]["decision"] == "hold"
    assert got["B-HOLD"]["reasons"] == ["defect rate 25.0% (1 of 4) above limit 5.0%"]
    assert got["B-REINSPECT"]["decision"] == "re_inspect"
    assert got["B-HOLD"]["figures"]["defect_rate"] == "0.250000"


def test_pending_scans_hold_an_open_batch(world, monkeypatch):
    _batch_with("B-P", 2, ["pass", "pass"])
    monkeypatch.setattr(vision, "pending_scans", lambda b: ["B-P-0002"])
    r = world.client.get("/batches/B-P/dispatch", headers=world.auth("A_operator")).json()
    assert r["decision"] == "hold" and "1 unresolved UNSURE or pending scan(s)" in r["reasons"]


def test_missing_limits_is_a_hold_not_a_crash(world, no_pending):
    _batch_with("B-NOLIM", 2, ["pass", "pass"], limits=None)
    r = world.client.get("/batches/B-NOLIM/dispatch", headers=world.auth("A_owner")).json()
    assert r["decision"] == "hold" and r["limits"] is None
    assert r["reasons"] == ["buyer dispatch limits are not set on this batch"]


@pytest.mark.parametrize("bid, finals, limits", [("B-D1", ["pass", "pass", "pass", "fail"], LIMITS),
                                                 ("B-D2", ["pass", "pass"], None)])
def test_decide_needs_no_caller_and_matches_the_endpoint(world, no_pending, bid, finals, limits):
    """R-25: the report manifest runs inside the signing transaction with no caller."""
    from backend.app.db.models_core import Batch
    from backend.app.db.session import SessionLocal
    from backend.app.services.report.manifest_builder import NO_LIMITS_REASON
    from backend.app.services.rules.dispatch import decide
    from backend.app.services.trust.append import records_for_batch

    _batch_with(bid, 4, finals, limits=limits)
    with SessionLocal() as s:
        d = decide(s.get(Batch, bid), records_for_batch(bid, s))
    r = world.client.get(f"/batches/{bid}/dispatch", headers=world.auth("A_owner")).json()
    assert (d.decision, d.reasons, d.figures.model_dump()) == (r["decision"], r["reasons"], r["figures"])
    if limits is None:
        assert d.reasons == [NO_LIMITS_REASON] and d.limits is None  # one sentence, one place


def test_a_reused_photo_blocks_ready():
    """R-21: the same full-resolution photo for two scans holds the batch until someone looks."""
    recs = [{"final_verdict": "pass", "image_sha256_full": h} for h in ("a" * 64, "b" * 64, "a" * 64, "a" * 64)]
    stats, fig = stats_from_records(recs, 4)
    assert fig.blocking_flags == ["2 scan(s) reuse the photo of another scan"]
    assert dispatch_decision(stats, LIMITS) == ("hold", ["blocking: 2 scan(s) reuse the photo of another scan"])
    unique = [{"final_verdict": "pass", "image_sha256_full": h * 64} for h in "abcd"]
    assert stats_from_records(unique, 4)[1].blocking_flags == []


def test_buyer_cannot_read_the_dispatch_screen(world):
    assert world.client.get("/batches/B-A/dispatch", headers=world.auth("A_buyer")).status_code == 403


# ---- AQL block ----------------------------------------------------------------------------

# Test-only values chosen for the test. They are NOT taken from ISO 2859-1.
TEST_PLAN = {
    "source": "unit-test plan (not ISO values)",
    "inspection_level": "TEST",
    "defect_classes": {"tear": "critical", "stain": "major", "scratch": "minor"},
    "rows": [
        {"lot_min": 1, "lot_max": 50, "sample_size": 8,
         "classes": {"critical": {"aql": "T0", "accept": 0, "reject": 1},
                     "major": {"aql": "T1", "accept": 1, "reject": 2}}},
        {"lot_min": 51, "lot_max": 500, "sample_size": 20,
         "classes": {"critical": {"aql": "T0", "accept": 0, "reject": 1},
                     "major": {"aql": "T1", "accept": 2, "reject": 3},
                     "minor": {"aql": "T2", "accept": 3, "reject": 4}}},
    ],
}


@pytest.fixture
def plan_file():
    path = get_settings().DATA_DIR / "aql_plan.json"

    def write(obj):
        path.write_text(json.dumps(obj) if not isinstance(obj, str) else obj, encoding="utf-8")

    yield write
    path.unlink(missing_ok=True)


def _fails(*types):
    return [draft(final_verdict="fail", defect_type=t) for t in types]


def test_no_plan_file_means_not_configured():
    out = aql.aql_result(100, _fails("stain"))
    assert out.status == "not_configured" and out.meets is None and "not configured" in out.message


@pytest.mark.parametrize("bad", ["{not json", {"source": "x"},
                                 {**TEST_PLAN, "rows": [{**TEST_PLAN["rows"][0], "lot_max": 60},
                                                        TEST_PLAN["rows"][1]]},       # overlap
                                 {**TEST_PLAN, "rows": [{**TEST_PLAN["rows"][0], "classes": {
                                     "major": {"aql": "T", "accept": 2, "reject": 2}}}]}])
def test_invalid_plan_is_reported_not_raised(plan_file, bad):
    plan_file(bad)
    assert aql.aql_result(100, []).status == "invalid_plan"


def test_lot_outside_the_plan(plan_file):
    plan_file(TEST_PLAN)
    out = aql.aql_result(5000, [])
    assert out.status == "lot_not_covered" and out.meets is None


def test_counts_per_class_against_accept_numbers(plan_file):
    plan_file(TEST_PLAN)
    records = _fails("stain", "stain", "scratch") + [draft(final_verdict="pass")] * 7
    out = aql.aql_result(100, records)
    by = {c.defect_class: (c.found, c.accept, c.meets) for c in out.classes}
    assert by == {"critical": (0, 0, True), "major": (2, 2, True), "minor": (1, 3, True)}
    assert out.meets is True and out.sample_size == 20 and out.full_inspection is False

    out = aql.aql_result(100, records + _fails("tear"))
    assert out.meets is False  # one critical defect, accept 0


def test_unclassified_defects_block_a_met_claim(plan_file):
    plan_file(TEST_PLAN)
    out = aql.aql_result(100, _fails("crease", "stain"))
    assert out.unclassified_found == 1 and out.meets is None


def test_full_inspection_is_labelled(plan_file):
    plan_file(TEST_PLAN)
    out = aql.aql_result(10, [draft(final_verdict="pass")] * 10)
    assert out.full_inspection is True and "optional comparison" in out.message


def test_dispatch_endpoint_carries_the_aql_block(world, no_pending, plan_file):
    plan_file(TEST_PLAN)
    _batch_with("B-AQL", 60, ["pass"] * 60)
    r = world.client.get("/batches/B-AQL/dispatch", headers=world.auth("A_owner")).json()
    assert r["aql"]["status"] == "ok" and r["aql"]["full_inspection"] is True
