"""P1 Task 10: evaluation statistics, severity measurement, synthetic dataset."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from backend.app.services.vision import severity

ROOT = Path(__file__).resolve().parents[2]


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ev = _script("eval")
cs = _script("check_split")


def test_wilson_interval():
    lo, hi = ev.wilson(0, 48)
    assert lo == 0 and hi == pytest.approx(0.074, abs=0.001)  # zero escapes in 48 still allows ~7%
    lo, hi = ev.wilson(5, 10)
    assert lo < 0.5 < hi
    assert ev.wilson(0, 0) == (0.0, 1.0)


def test_auroc():
    assert ev.auroc([0.1, 0.2], [0.3, 0.4]) == 1.0
    assert ev.auroc([0.3], [0.3]) == 0.5
    assert ev.auroc([], [1.0]) is None


def _item(label, band, score, kind="", area=0.0, light="A", sev=None):
    return {"label": label, "band": band, "score": score, "defect_type": kind, "area": area, "lighting": light,
            "severity": sev}


def test_summary_counts_escapes_false_rejects_and_groups():
    items = [_item("good", "pass", 0.1), _item("good", "fail", 0.9), _item("good", None, None),
             _item("defect", "pass", 0.2, "stain", 0.5), _item("defect", "fail", 0.9, "stain", 2.0, sev=2.5),
             _item("defect", "unsure", 0.6, "tear", 4.0, light="B", sev=3.0)]
    s = ev.summarize(items)
    assert s["escape_rate"]["k"] == 1 and s["escape_rate"]["n"] == 3
    assert s["false_reject_rate"]["k"] == 1 and s["false_reject_rate"]["n"] == 2
    assert s["gate_refused"]["k"] == 1
    assert s["defects_caught_by_type"]["stain"]["k"] == 1 and s["defects_caught_by_type"]["tear"]["k"] == 1
    assert set(s["defects_caught_by_size"]) == {"< 1% of item", "1-3%", "> 3%"}
    assert s["severity"]["n"] == 2 and s["severity"]["mean_error_pct_points"] == pytest.approx(-0.25)


def test_detection_limit():
    items = [_item("defect", "pass", 0.2, "stain", a) for a in (0.1, 0.3)]
    items += [_item("defect", "fail", 0.9, "stain", a) for a in (0.2, 0.5, 0.8, 1.0, 2.0, 3.0)]
    cap = ev.detection_limit(items)
    assert cap == {"limit_pct": 0.5, "n_at_or_above": 5, "largest_missed_pct": 0.3}
    assert ev.detection_limit(items[:4])["limit_pct"] is None  # too few above the largest miss


def test_limit_pairs_are_ordered_by_measured_area_not_score():
    limits = [{"defect_type": "tear", "limit_kind": "worst_acceptable", "score": 4.4, "severity": 0.17},
              {"defect_type": "tear", "limit_kind": "least_unacceptable", "score": 4.0, "severity": 0.23}]
    [pair] = ev.limit_pairs(limits)
    assert pair["ordered"]


def test_human_baseline():
    truth = {"i1": "good", "i2": "defect", "i3": "defect"}
    rows = [{"item_id": "i1", "inspector": "asha", "verdict": "fail", "seconds": "4"},
            {"item_id": "i2", "inspector": "asha", "verdict": "pass", "seconds": "6"},
            {"item_id": "i3", "inspector": "asha", "verdict": "fail", "seconds": "5"},
            {"item_id": "zz", "inspector": "asha", "verdict": "fail", "seconds": "5"}]  # not in the test split
    h = ev.human_summary(rows, truth)["asha"]
    assert h["escapes"]["k"] == 1 and h["escapes"]["n"] == 2
    assert h["false_rejects"]["k"] == 1 and h["seconds_per_item"] == 5


def test_severity_counts_off_colour_pixels_inside_the_hot_area():
    rng = np.random.default_rng(0)
    goods = np.clip(0.6 + rng.normal(0, 0.03, (4, 100, 100, 3)), 0, 1).astype(np.float32)
    mean, std = severity.colour_stats(goods)
    x = goods[0].copy()
    x[40:50, 40:50] = 0.1  # a 10 x 10 stain = 1% of the item
    amap = np.zeros((100, 100), np.float32)
    amap[30:60, 30:60] = 1.0  # the coarse map lights up a much bigger area (9%)
    [(box, area)] = severity.measure(amap, 0.5, None, x, mean, std)
    assert box == (30, 30, 30, 30) and area == pytest.approx(1.0, abs=0.1)
    # no colour statistics (or nothing off-colour): the map's own area, never less
    [(_, coarse)] = severity.measure(amap, 0.5, None, x, None, None)
    assert coarse == pytest.approx(9.0)


def test_synthetic_dataset_passes_the_checker(tmp_path):
    out = tmp_path / "synth"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "synth_defects.py"), "--out", str(out),
                        "--setup", "4", "--good", "4", "--bad", "4"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    rep = cs.check(out / "metadata.csv", min_setup_good=4, min_test_good=4, min_test_defect=4)
    assert rep.ok, rep.errors
    assert (out / "capture.json").exists()
