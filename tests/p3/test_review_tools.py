"""agents/tools/review_tools.py (P3 Task 5): the read-only tools of the Batch Review Agent."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import event, update

from backend.app.agents.lyzr_client import check_outbound
from backend.app.agents.tools import TOOLS, call_tool, override_reasons, tool_list
from backend.app.agents.tools import review_tools as rt
from backend.app.db.models_core import Batch
from backend.app.db.session import WriteSession, engine, write_engine
from backend.app.services.report.manifest_builder import build_manifest
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record, records_for_batch
from backend.app.services.trust.bundle_verify import COUNT_FIELDS, recompute_counts
from tests.fixtures import draft, sha

ROOT = Path(__file__).resolve().parents[2]
B014 = "B-014"


@pytest.fixture(scope="module")
def b014(tmp_path_factory) -> str:
    spec = importlib.util.spec_from_file_location("seed_demo_rt", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(out_dir=tmp_path_factory.mktemp("seed"), load_db=True)
    return B014


def run(name, batch_id=B014, **args):
    return call_tool(name, args, batch_id)


def _small(bid: str, records: list[dict], status: str = "complete") -> str:
    testing.make_open_batch(bid, unit_id="U-RT", product_id="P-RT", size=max(len(records), 1))
    for i, r in enumerate(records):
        append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-{i:04d}", model_version="pm-test",
                                 image_sha256_full=sha(f"{bid}-{i}"), **r), f"idem-{bid}-{i}")
    with WriteSession.begin() as s:
        s.execute(update(Batch).where(Batch.batch_id == bid).values(
            status=status, buyer_limits_json='{"max_defect_rate":"0.500000","min_coverage":"0.100000"}'))
    return bid


# ---- B-014: what the seeded batch actually contains -------------------------------------

def test_batch_summary_is_the_report_manifest(b014):
    out = run("batch_summary")
    assert (out.scanned, out.final_pass, out.final_fail, out.unsure_resolved, out.overrides) == (100, 90, 10, 8, 2)
    assert out.defect_rate == "0.100000" and out.dispatch.decision == "hold" and out.seeded is True
    assert out.operators == ["op1", "op2", "op3"]
    recount = recompute_counts(records_for_batch(b014))
    assert {"scanned": out.scanned, "pass": out.final_pass, "fail": out.final_fail,
            "unsure_resolved": out.unsure_resolved, "defect_rate": out.defect_rate} == \
        {f: recount[f] for f in COUNT_FIELDS}


def test_override_stats_find_op3_at_40_percent(b014):
    out = run("override_stats")
    op = {o.operator_id: o for o in out.operators}
    assert (op["op3"].ai_fail_calls, op["op3"].overridden_fail_calls, op["op3"].fail_override_rate) == \
        (5, 2, "0.400000")
    assert op["op1"].fail_override_rate == op["op2"].fail_override_rate == "0.000000"
    assert out.highest_fail_override_operator == "op3" and out.total_overrides == 2
    assert out.total_overrides == run("batch_summary").overrides  # one override definition


def test_find_duplicates_finds_three_pairs(b014):
    out = run("find_duplicates")
    assert out.duplicate_scans == 3
    assert [g.serial_ids for g in out.groups] == [["B014-0003", "B014-0093"], ["B014-0006", "B014-0096"],
                                                 ["B014-0009", "B014-0099"]]
    assert all(g.operator_ids == ["op3"] for g in out.groups)
    flag = {f.code: f.count for f in run("batch_summary").flags}["DUPLICATE_IMAGE"]
    assert out.duplicate_scans == flag
    assert out.near_duplicates.startswith("not available")


def test_lighting_finds_the_poor_stretch(b014):
    out = run("lighting_and_capture_stats")
    assert out.low_lighting_serials == [f"B014-{i:04d}" for i in range(71, 79)]
    assert (out.low_lighting_scans, out.longest_low_lighting_run) == (8, 8)
    assert out.low_lighting_threshold == "0.700000" and "heuristic" in out.low_lighting_note
    assert out.gate_failures == {"alignment": 2} and (out.lot_card_unreadable, out.lot_card_mismatch) == (3, 1)
    assert [c.camera_id for c in out.cameras] == ["cam-laptop-1"] and out.source == "seeded"


@pytest.mark.parametrize("product,gray_card,unused", [
    ("P-02", "off", True), ("P-02", "on", False), ("P01", "off", False),
])
def test_review_lot_card_policy(b014, monkeypatch, product, gray_card, unused):
    batch, records = rt._load(b014)
    batch.product_id = product  # detached review input
    settings = rt.capture_config.load(product)
    settings.config.gray_card = gray_card
    monkeypatch.setattr(rt, "_load", lambda _: (batch, records))
    monkeypatch.setattr(rt.capture_config, "load", lambda _: settings)
    summary = run("batch_summary").model_dump()
    lighting = run("lighting_and_capture_stats")
    assert summary.get("lot_card") == ("not used for this product" if unused else None)
    assert ("LOT_CARD_UNREADABLE" in {f["code"] for f in summary["flags"]}) == (not unused)
    assert lighting.lot_card_unreadable == (0 if unused else 3)
    assert lighting.lot_card_mismatch == 1


def test_second_opinions_only_where_recorded(b014):
    out = run("second_opinion_stats")
    assert out.available and [o.operator_id for o in out.operators] == ["op1"]
    op1 = out.operators[0]
    assert (op1.scans_with_second_opinion, op1.operator_pass_ai_fail, op1.agree_with_ai) == (34, 2, 29)
    assert "not available for op2, op3" in out.note


def test_closest_calls_are_sorted_by_distance(b014):
    out = run("closest_calls", limit="3")
    assert len(out.calls) == 3
    assert [c.distance for c in out.calls] == sorted(c.distance for c in out.calls)
    assert run("closest_calls").calls[:3] == out.calls  # default limit 5


def test_get_scan_returns_one_record_without_hashes_or_reason(b014):
    rec = next(r for r in records_for_batch(b014) if r["human_override"] and r["ai_verdict"] == "fail")
    out = run("get_scan", serial_id=rec["serial_id"])
    assert out.found and out.scan.override_decision == "pass" and out.scan.has_override_reason
    dumped = out.model_dump_json()
    assert rec["human_override"]["reason"] not in dumped
    assert rec["image_sha256_full"] not in dumped and "sha256" not in dumped


def test_override_reasons_are_read_separately(b014):
    rec = next(r for r in records_for_batch(b014) if r["human_override"] and r["ai_verdict"] == "fail")
    assert override_reasons(b014, [rec["serial_id"], "B014-0001"]) == \
        {rec["serial_id"]: rec["human_override"]["reason"]}


# ---- session-bound batch ----------------------------------------------------------------

def test_a_batch_id_in_the_args_is_overwritten_by_the_session_batch(b014):
    other = _small("B-RT-OTHER", [{}, {}])
    out = call_tool("batch_summary", {"batch_id": other}, b014)
    assert out.batch_id == b014 and out.scanned == 100


def test_get_scan_cannot_reach_another_batch(b014):
    other = _small("B-RT-OTHER2", [{}])
    out = call_tool("get_scan", {"serial_id": f"{other}-0000", "batch_id": other}, b014)
    assert out.found is False and out.scan is None


# ---- invalid input ----------------------------------------------------------------------

def test_unknown_tool_raises_key_error(b014):
    with pytest.raises(KeyError):
        call_tool("delete_batch", {}, b014)


@pytest.mark.parametrize("name, args", [
    ("closest_calls", {"limit": "0"}), ("closest_calls", {"limit": "11"}), ("closest_calls", {"limit": 5}),
    ("get_scan", {}), ("get_scan", {"serial_id": "../x"}), ("batch_summary", {"extra": "1"}),
])
def test_invalid_args_raise_validation_error(b014, name, args):
    with pytest.raises(ValidationError):
        call_tool(name, args, b014)


def test_unknown_batch_is_not_found():
    from backend.app.core.errors import DomainError

    with pytest.raises(DomainError) as e:
        call_tool("override_stats", {}, "B-NOPE")
    assert e.value.code.value == "NOT_FOUND"


# ---- not available, never invented --------------------------------------------------------

def test_no_second_opinions_says_not_available():
    out = run("second_opinion_stats", _small("B-RT-NOSO", [{}, {}]))
    assert out.available is False and out.operators == [] and out.note.startswith("not available")


def test_an_operator_with_no_ai_fail_has_no_fail_override_rate():
    out = run("override_stats", _small("B-RT-NOFAIL", [{}, {}]))
    assert out.operators[0].fail_override_rate is None and out.highest_fail_override_operator is None


def test_unseeded_batch_lighting_source_is_recorded():
    assert run("lighting_and_capture_stats", _small("B-RT-REC", [{}])).source == "recorded"


# ---- shape rules ----------------------------------------------------------------------------

def _floats(o):
    if isinstance(o, float):
        return [o]
    if isinstance(o, dict):
        return [f for v in o.values() for f in _floats(v)]
    if isinstance(o, list):
        return [f for v in o for f in _floats(v)]
    return []


@pytest.mark.parametrize("name", list(TOOLS))
def test_every_output_is_float_free_and_passes_the_outbound_guard(b014, name):
    args = {"serial_id": "B014-0057"} if name == "get_scan" else {}
    out = call_tool(name, args, b014).model_dump(mode="json")
    assert _floats(out) == []
    assert check_outbound({"tool_output": out}) is None


@pytest.mark.parametrize("name", list(TOOLS))
def test_every_tool_reads_twice_and_never_writes(b014, name):
    args = {"serial_id": "B014-0057"} if name == "get_scan" else {}
    statements: list[str] = []

    def log(conn, cursor, statement, *a):
        statements.append(statement.strip().split()[0].upper())

    for eng in (engine, write_engine):
        event.listen(eng, "before_cursor_execute", log)
    try:
        call_tool(name, args, b014)
    finally:
        for eng in (engine, write_engine):
            event.remove(eng, "before_cursor_execute", log)
    assert statements == ["SELECT", "SELECT"]


def test_tool_list_names_every_tool_and_its_args():
    listed = {t["tool"]: t["args"] for t in tool_list()}
    assert set(listed) == set(TOOLS) == {"batch_summary", "override_stats", "find_duplicates",
                                         "lighting_and_capture_stats", "closest_calls",
                                         "second_opinion_stats", "get_scan"}
    assert listed["get_scan"] == ["serial_id"] and listed["closest_calls"] == ["limit"]
    assert check_outbound({"allowed_tools": tool_list()}) is None


def test_summary_matches_build_manifest_for_a_small_batch():
    from backend.app.db.session import SessionLocal

    bid = _small("B-RT-MAN", [{}, {"ai_verdict": "fail", "final_verdict": "fail", "defect_type": "stain"}])
    with SessionLocal() as s:
        m = build_manifest(s.get(Batch, bid), records_for_batch(bid, s))
    out = run("batch_summary", bid)
    assert (out.final_pass, out.final_fail, out.defect_rate) == (m["pass"], m["fail"], m["defect_rate"])
    assert rt.LOW_LIGHTING == "0.700000"
