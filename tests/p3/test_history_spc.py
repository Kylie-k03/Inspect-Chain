"""services/history/spc.py and stats.py (P3 Task 9): exact p-chart and the stats row.

Exact fractions, signal decided without a square root, the spec floor, provisional limits,
scanned = 0 left out, model segments and annotations; the stats row recomputed from records.
"""

from __future__ import annotations

import copy
import json
import math
import re
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from backend.app.core.errors import DomainError
from backend.app.services.history import spc
from backend.app.services.history.spc import ChartRow, centre, is_signal, limits, pchart
from backend.app.services.history.stats import build_stats, from_row, to_row
from backend.app.services.trust.bundle_verify import recompute_counts

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "verifier" / "sample_bundle" / "bundle.json"
SIX = re.compile(r"^\d+\.\d{6}$")


def row(i: int, scanned: int = 100, fail: int = 3, model: str = "pm-2", rules: str | None = "v2",
        seeded: bool = True, imported_at: str = "", batch_id: str | None = None) -> ChartRow:
    return ChartRow(batch_id=batch_id or f"H-{i:03d}", signed_at=f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}.000Z",
                    scanned=scanned, fail=fail, seeded=seeded, model_version=model, rule_set_version=rules,
                    imported_at=imported_at)


# ---- the maths, exactly ---------------------------------------------------------------------

def test_centre_is_the_exact_baseline_rate():
    base = [row(i, scanned=100 + i, fail=i % 4) for i in range(20)]
    assert centre(base) == Fraction(sum(i % 4 for i in range(20)), sum(100 + i for i in range(20)))


def test_limits_match_the_formula():
    pbar = Fraction(3, 100)
    for n in (80, 100, 137, 200):
        ucl, lcl = limits(n, pbar)
        sigma = math.sqrt(0.03 * 0.97 / n)  # float only as an independent cross-check here
        assert abs(Decimal(ucl) - Decimal(str(round(0.03 + 3 * sigma, 6)))) <= Decimal("0.000001")
        assert lcl == "0.000000" or abs(Decimal(lcl) - Decimal(str(round(0.03 - 3 * sigma, 6)))) <= Decimal("0.000001")


def test_a_point_exactly_on_the_ucl_is_not_a_signal():
    """pbar 0.1, n 25: UCL = 0.1 + 3 * 0.06 = 0.28 exactly; 7/25 = 0.28 is ON the line."""
    pbar = centre([row(0, scanned=200, fail=20)])
    assert pbar == Fraction(1, 10) and limits(25, pbar)[0] == "0.280000"
    assert not is_signal(7, 25, pbar) and is_signal(8, 25, pbar)


def test_the_signal_never_depends_on_the_rounded_limit():
    """F 2 / S 207, n 148, f 5: p and UCL are both "0.033784" as six-decimal strings, but the
    exact p is above the exact UCL, so it IS a signal."""
    pbar = centre([row(0, scanned=207, fail=2)])
    ucl, _ = limits(148, pbar)
    assert spc.ratio6(5, 148) == ucl == "0.033784"
    assert is_signal(5, 148, pbar)
    exact_ucl_sq = (Fraction(5, 148) - pbar) ** 2 * 148
    assert exact_ucl_sq > 9 * pbar * (1 - pbar)  # the same test, written out


def test_no_square_root_is_taken_to_decide_a_signal(monkeypatch):
    monkeypatch.setattr(spc, "limits", lambda n, pbar: ("9.999999", "0.000000"))  # display only
    chart = pchart([row(i) for i in range(20)] + [row(20, fail=30)])
    assert chart.points[-1].signal and chart.points[-1].ucl == "9.999999"


# ---- spec "Cases that break" -------------------------------------------------------------

def test_a_zero_defect_baseline_uses_the_floor_so_limits_are_not_zero_width():
    base = [row(i, fail=0) for i in range(20)]  # S = 2000 scans, no FAIL
    chart = pchart(base)
    seg = chart.segments[0]
    assert seg.centre == "0.000250"  # 1 / (2 * 2000)
    assert all(Decimal(p.ucl) > Decimal(seg.centre) > 0 for p in chart.points)
    assert not any(p.signal for p in chart.points)


def test_one_defect_can_still_signal_at_a_larger_baseline():
    """Documented spec behaviour: zero-defect baseline of 2000 scans, one FAIL in a batch of 100
    (0.010000) is above UCL 0.004993."""
    chart = pchart([row(i, fail=0) for i in range(20)] + [row(20, fail=1)])
    last = chart.points[-1]
    assert (last.p, last.ucl, last.signal) == ("0.010000", "0.004993", True)
    small = pchart([row(i, scanned=50, fail=0) for i in range(4)] + [row(4, scanned=200, fail=1)])
    assert small.points[-1].signal is False  # S = 200: one FAIL in 200 stays inside


def test_fewer_batches_than_baseline_n_are_provisional():
    assert pchart([row(i) for i in range(19)]).segments[0].provisional is True
    assert pchart([row(i) for i in range(20)]).segments[0].provisional is False
    assert spc.BASELINE_N == 20


def test_batches_with_nothing_scanned_are_left_out():
    chart = pchart([row(0, scanned=0, fail=0)] + [row(i) for i in range(1, 21)])
    assert [p.batch_id for p in chart.points] == [f"H-{i:03d}" for i in range(1, 21)]
    assert pchart([row(0, scanned=0, fail=0)]).points == []


def test_a_model_change_starts_a_new_segment_and_is_annotated():
    rows = [row(i, fail=3, model="pm-2") for i in range(20)] + [row(20 + i, fail=1, model="pm-3") for i in range(5)]
    chart = pchart(rows)
    assert [(s.model_version, s.centre, s.provisional) for s in chart.segments] == \
        [("pm-2", "0.030000", False), ("pm-3", "0.010000", True)]
    assert [(a.kind, a.after_batch_id, a.at_batch_id, a.from_version, a.to_version) for a in chart.annotations] == \
        [("model", "H-019", "H-020", "pm-2", "pm-3")]
    assert {p.segment for p in chart.points if p.model_version == "pm-3"} == {1}


def test_a_rule_change_is_a_marker_only():
    rows = [row(i, rules="v2") for i in range(10)] + [row(10 + i, rules="v3") for i in range(10)]
    chart = pchart(rows)
    assert len(chart.segments) == 1
    assert [(a.kind, a.from_version, a.to_version) for a in chart.annotations] == [("rules", "v2", "v3")]


def test_the_latest_import_of_a_batch_is_used_once():
    rows = [row(i) for i in range(5)]
    rows += [row(2, fail=9, imported_at="2026-12-01T00:00:00.000Z")]  # re-export after an amendment
    chart = pchart(rows)
    assert [p.batch_id for p in chart.points].count("H-002") == 1
    assert next(p for p in chart.points if p.batch_id == "H-002").fail == 9


def test_output_values_are_six_decimal_strings_never_floats():
    chart = pchart([row(i, scanned=80 + i, fail=i % 5) for i in range(25)])
    for p in chart.points:
        assert all(isinstance(v, str) and SIX.match(v) for v in (p.p, p.ucl, p.lcl))
    assert SIX.match(chart.segments[0].centre)
    assert "float" not in json.dumps(chart.model_dump()) and not any(
        isinstance(v, float) for p in chart.points for v in p.model_dump().values())


# ---- stats from the verified records ---------------------------------------------------------

@pytest.fixture(scope="module")
def sample() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def test_stats_are_recomputed_from_the_records(sample):
    s = build_stats(sample, "a" * 64)
    counts = recompute_counts(sample["records"])
    assert (s.scanned, s.pass_, s.fail, s.unsure_resolved, s.defect_rate) == \
        (counts["scanned"], counts["pass"], counts["fail"], counts["unsure_resolved"], counts["defect_rate"])
    assert (s.scanned, s.fail, s.unsure_resolved, s.defect_rate) == (100, 10, 8, "0.100000")
    assert s.defect_mix == sample["report_manifest"]["defect_mix"] and sum(s.defect_mix.values()) == 10


def test_stats_never_read_the_manifest_numbers(sample):
    lying = copy.deepcopy(sample)
    lying["report_manifest"].update({"fail": 0, "pass": 100, "defect_rate": "0.000000", "unsure_resolved": 0})
    s = build_stats(lying, "a" * 64)  # the importer would refuse this bundle; stats still ignore it
    assert (s.fail, s.defect_rate, s.unsure_resolved) == (10, "0.100000", 8)


def test_unsure_resolved_counts_every_ai_unsure(sample):
    assert build_stats(sample, "a" * 64).unsure_resolved == sum(r["ai_verdict"] == "unsure" for r in sample["records"])


def test_descriptors_come_from_signed_parts(sample):
    s = build_stats(sample, "b" * 64)
    assert s.model_version == "pm-3" == sample["records"][0]["model_version"]
    assert s.rule_set_version == sample["rules"]["version"] == "v3"
    assert (s.root, s.rules_sha256) == (sample["signature"]["covers"]["root"], sample["signature"]["covers"]["rules"])
    assert (s.product_id, s.seeded, s.key_fingerprint) == ("P01", True, sample["signature"]["fingerprint"])


def test_two_models_in_one_batch_are_refused(sample):
    mixed = copy.deepcopy(sample)
    mixed["records"][5]["model_version"] = "pm-4"
    with pytest.raises(DomainError) as e:
        build_stats(mixed, "a" * 64)
    assert e.value.code.value == "BAD_SHAPE"


def test_a_row_round_trips(sample):
    s = build_stats(sample, "c" * 64)
    assert from_row(to_row(s, "U-01", "2026-12-05T00:00:00.000Z")) == s
