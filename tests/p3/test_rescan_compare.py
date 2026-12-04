"""services/rescan/outcome.py (P3 Task 8): the small-sample comparison, exact maths.

One test per spec "Cases that break", the three outcomes, and the tail and power functions
against a direct Fraction calculation.
"""

from __future__ import annotations

import importlib
import itertools
import re
from fractions import Fraction
from math import comb
from pathlib import Path

import pytest

from backend.app.schemas.rescan_result import RescanResult
from backend.app.services import rescan
from backend.app.services.rescan import outcome as oc
from backend.app.services.trust.bundle import shipped_score_summary
from tests.fixtures import draft

SIX = re.compile(r"^\d+\.\d{6}$")
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
CFG = oc.RescanConfig(batch_id="B-014", bundle_model_version="pm-3", shipped_p95="0.400000",
                      p0="0.030000", alpha="0.050000")
OK = oc.Conditions(model_version="pm-3", gate_ok=True)


def direct_tail(n: int, p: Fraction, k: int) -> Fraction:
    return sum((comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(max(k, 0), n + 1)), Fraction(0))


def frac(x: oc.Exact) -> Fraction:
    return Fraction(*x)


def run(verdicts, scores=None, cfg=CFG, cond=OK) -> RescanResult:
    scores = scores or ["0.300000"] * len(verdicts)
    return oc.compare(scores, verdicts, cfg, cond)


# ---- the package name ---------------------------------------------------------------------

def test_rescan_compare_is_the_function_even_after_importing_the_module():
    importlib.import_module("backend.app.services.rescan.outcome")
    assert rescan.compare is oc.compare and callable(rescan.compare)
    assert not (Path(oc.__file__).parent / "compare.py").exists()


# ---- the three outcomes ---------------------------------------------------------------------

def test_consistent_five_items_one_fail():
    r = run(["fail", "pass", "pass", "pass", "pass"])
    assert (r.outcome, r.reason, r.fail_count, r.items_scanned) == ("consistent", None, 1, 5)
    assert r.p_fail == "0.141266" and r.label == "small-sample check"


def test_inconsistent_five_items_two_fails():
    r = run(["fail", "fail", "pass", "pass", "pass"])
    assert (r.outcome, r.p_fail) == ("inconsistent", "0.008472")


def test_inconclusive_four_items():
    r = run(["pass"] * 4)
    assert (r.outcome, r.reason, r.p_fail, r.p_shift) == ("inconclusive", "too_few_items", None, None)


# ---- spec "Cases that break" -------------------------------------------------------------

def test_shipped_p95_comes_from_final_pass_scores_only():
    """FAIL scores are high: a p95 over all scans would be one of them."""
    recs = [draft(detector_score=f"0.{300 + i:03d}000", final_verdict="pass") for i in range(19)]
    recs += [draft(detector_score="0.900000", final_verdict="fail", ai_verdict="fail")] * 5
    summary = shipped_score_summary(recs)
    assert summary["count"] == 19 and summary["p95"] == "0.318000"
    all_scores = sorted(r["detector_score"] for r in recs)
    assert all_scores[-2] == "0.900000" != summary["p95"]  # what an all-scans p95 would give
    cfg = oc.RescanConfig("B-T", "pm-3", summary["p95"], "0.030000", "0.050000")
    r = run(["pass"] * 5, ["0.320000"] * 5, cfg=cfg)  # above the shipped p95: all shifted
    assert r.shipped_p95 == "0.318000" and r.shifted_count == 5 and r.outcome == "inconsistent"


@pytest.mark.parametrize("n", [0, 1, 4])
def test_fewer_than_five_items_is_inconclusive(n):
    r = run(["fail"] * n)
    assert (r.outcome, r.reason) == ("inconclusive", "too_few_items")


def test_a_different_model_is_inconclusive():
    r = run(["pass"] * 5, cond=oc.Conditions(model_version="pm-4", gate_ok=True))
    assert (r.outcome, r.reason, r.model_version, r.bundle_model_version) == \
        ("inconclusive", "model_mismatch", "pm-4", "pm-3")


def test_a_failed_capture_gate_is_inconclusive():
    r = run(["pass"] * 5, cond=oc.Conditions(model_version="pm-3", gate_ok=False))
    assert (r.outcome, r.reason) == ("inconclusive", "conditions_differ")


def test_reasons_are_checked_in_the_spec_order():
    bad = oc.Conditions(model_version="pm-4", gate_ok=False)
    assert run(["pass"] * 4, cond=bad).reason == "too_few_items"
    assert run(["pass"] * 5, cond=bad).reason == "model_mismatch"


def test_damaged_items_are_excluded_not_counted_as_fail():
    r = run(["pass"] * 5, cond=oc.Conditions(model_version="pm-3", gate_ok=True, items_excluded=3))
    assert (r.items_scanned, r.items_excluded, r.fail_count, r.outcome) == (5, 3, 0, "consistent")


def test_zero_fails_and_zero_shifted_give_a_tail_of_one():
    r = run(["pass"] * 5, ["0.100000"] * 5)
    assert (r.fail_count, r.shifted_count, r.p_fail, r.p_shift) == (0, 0, "1.000000", "1.000000")
    assert oc.tail(7, "0.030000", 0) == (10**42, 10**42)


def test_every_outcome_is_labelled_small_sample_check():
    for r in (run(["pass"] * 5), run(["fail"] * 5), run(["pass"] * 2)):
        assert r.label == "small-sample check"
        assert r.model_dump()["label"] == "small-sample check"


def test_lighting_and_camera_warnings_are_shown_but_never_decide():
    warn = ["Lighting on 2 item(s) is outside the recorded range.", "Buyer camera differs from cam-laptop-1."]
    r = run(["pass"] * 5, cond=oc.Conditions(model_version="pm-3", gate_ok=True, warnings=warn))
    assert r.outcome == "consistent" and r.condition_warnings == warn


def test_values_are_six_decimal_strings():
    r = run(["fail", "pass", "pass", "pass", "pass", "pass"], ["0.500000"] + ["0.300000"] * 5)
    for v in (r.p_fail, r.p_shift, r.alpha, r.p0, r.shipped_p95):
        assert isinstance(v, str) and SIX.match(v)
    assert not any(isinstance(v, float) for v in r.model_dump().values())


def test_alpha_is_compared_exactly_before_rounding():
    """n=6, k=2, p0 0.03: the tail is 0.01245587..., stored as "0.012456". With alpha "0.012456"
    it IS below alpha; comparing the rounded string would say it is not."""
    exact = oc.tail(6, "0.030000", 2)
    assert oc.six(exact) == "0.012456" and frac(exact) < Fraction(12456, 10**6)
    cfg = oc.RescanConfig("B-014", "pm-3", None, "0.030000", "0.012456")
    r = run(["fail", "fail", "pass", "pass", "pass", "pass"], cfg=cfg)
    assert r.p_fail == "0.012456" and r.outcome == "inconsistent"


# ---- the maths ---------------------------------------------------------------------------

def test_the_tail_matches_a_direct_fraction_sum():
    for n, k, p in itertools.product(range(0, 11), range(0, 12), ("0.000000", "0.020000", "0.030000",
                                                                  "0.050000", "0.123457", "1.000000")):
        if k > n:
            assert oc.tail(n, p, k) == (0, 1)
            continue
        assert frac(oc.tail(n, p, k)) == direct_tail(n, Fraction(oc.micro(p), 10**6), k), (n, k, p)


def test_the_p0_floor():
    assert oc.effective_p0("0.010000") == "0.020000" and oc.effective_p0("0.030000") == "0.030000"
    cfg = oc.RescanConfig("B-014", "pm-3", None, "0.010000", "0.050000")
    r = run(["fail"] + ["pass"] * 4, cfg=cfg)
    assert r.p0 == "0.020000" and r.p_fail == oc.six(oc.tail(5, "0.020000", 1)) == "0.096079"


@pytest.mark.parametrize("n", range(5, 11))
def test_two_fails_flip_the_fail_check_for_five_to_ten_items(n):
    assert oc.critical_k(n, "0.030000", "0.050000") == 2


def test_the_shift_check_needs_two_shifted_up_to_seven_items_then_three():
    def shifted(n, m):
        return run(["pass"] * n, ["0.500000"] * m + ["0.300000"] * (n - m)).outcome
    assert [shifted(n, 2) for n in range(5, 11)] == ["inconsistent"] * 3 + ["consistent"] * 3
    assert [shifted(n, 3) for n in range(5, 11)] == ["inconsistent"] * 6


def test_no_shift_check_without_a_shipped_p95():
    cfg = oc.RescanConfig("B-014", "pm-3", None, "0.030000", "0.050000")
    r = run(["pass"] * 5, ["0.990000"] * 5, cfg=cfg)
    assert (r.shifted_count, r.p_shift, r.shipped_p95, r.outcome) == (None, None, None, "consistent")


def test_power_matches_brute_force_enumeration():
    """power(n, p) summed over every one of the 2^n FAIL/PASS sequences."""
    for n in range(5, 11):
        k0 = oc.critical_k(n, "0.030000", "0.050000")
        for p in ("0.020000", "0.050000", "0.100000", "0.200000", "0.300000"):
            q = Fraction(oc.micro(p), 10**6)
            brute = sum((q ** sum(s) * (1 - q) ** (n - sum(s)) for s in itertools.product((0, 1), repeat=n)
                         if sum(s) >= k0), Fraction(0))
            assert frac(oc.power(n, p, "0.030000", "0.050000")) == brute, (n, p)


def test_bad_inputs_are_refused():
    with pytest.raises(ValueError):
        oc.micro("0.03")
    with pytest.raises(ValueError):
        oc.micro("1.500000")
    with pytest.raises(ValueError):
        oc.compare(["0.1"], [], CFG, OK)


def test_no_banned_words_in_the_module_strings():
    import ast

    tree = ast.parse(Path(oc.__file__).read_text(encoding="utf-8"))
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
               and isinstance(n.value, str) and id(n) not in docs]
    assert not [s for s in strings if BANNED.search(s)]
