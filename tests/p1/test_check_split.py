"""P1 Task 1: the dataset checker catches every listed problem."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("check_split", ROOT / "scripts" / "check_split.py")
cs = importlib.util.module_from_spec(spec)
sys.modules["check_split"] = cs  # dataclasses need the module registered while it loads
spec.loader.exec_module(cs)

COLS = ["item_id", "file", "product", "label", "defect_type", "defect_area_pct_roi", "lighting", "camera",
        "captured_at", "split", "limit_kind", "annotator1", "annotator2", "notes"]


def _img(path: Path, size=(160, 120)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.full((size[1], size[0], 3), 128, np.uint8))


def dataset(tmp: Path, setup=3, good=3, bad=3, edit=None) -> Path:
    rows = []
    n = 0

    def add(split, label, lighting="A", **kw):
        nonlocal n
        n += 1
        code = "G" if label == "good" else "D"
        file = f"{split}/P01-{code}-{lighting}-{n:03d}.jpg"
        _img(tmp / file, kw.pop("size", (160, 120)))
        row = dict.fromkeys(COLS, "")
        row.update(item_id=f"P01-{n:03d}", file=file, product="P01", label=label, lighting=lighting,
                   camera="cam1", split=split, annotator1="a", annotator2="b")
        if label == "defect":
            row.update(defect_type="stain", defect_area_pct_roi="2.5")
        row.update(kw)
        rows.append(row)

    for _ in range(setup):
        add("setup", "good")
    for _ in range(good):
        add("test", "good")
    for _ in range(bad):
        add("test", "defect")
    add("limit", "defect", limit_kind="worst_acceptable")
    add("limit", "defect", limit_kind="least_unacceptable")
    if edit:
        edit(rows)
    meta = tmp / "metadata.csv"
    with meta.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    return meta


def run(meta: Path):
    return cs.check(meta, min_setup_good=3, min_test_good=3, min_test_defect=3)


def test_a_clean_dataset_passes(tmp_path):
    rep = run(dataset(tmp_path))
    assert rep.ok, rep.errors
    assert rep.counts == {"setup good": 3, "test good": 3, "test defect": 3, "limit": 2}
    assert rep.warnings == []


def _set(i, **kw):
    return lambda rows: rows[i].update(kw)


@pytest.mark.parametrize("edit, fragment", [
    (_set(4, item_id="P01-001"), "LEAKAGE"),
    (_set(0, file="setup/missing.jpg"), "missing or unreadable"),
    (_set(0, label="ok"), "label must be good or defect"),
    (_set(0, split="train"), "split must be one of"),
    (_set(7, defect_type=""), "defect without a valid defect_type"),
    (_set(7, defect_area_pct_roi=""), "defect without a size"),
    (_set(0, defect_type="stain"), "good item must not have"),
    (_set(9, limit_kind=""), "limit samples need limit_kind"),
    (_set(1, camera="cam2"), "setup mixes cameras"),
])
def test_each_problem_is_reported(tmp_path, edit, fragment):
    rep = run(dataset(tmp_path, edit=edit))
    assert not rep.ok and any(fragment in e for e in rep.errors), rep.errors


def test_mixed_resolutions_are_caught(tmp_path):
    def resize_one(rows):
        _img(tmp_path / rows[4]["file"], (320, 240))  # a test photo at another resolution
    rep = run(dataset(tmp_path, edit=resize_one))
    assert any("test mixes cameras or resolutions" in e for e in rep.errors)


def test_too_few_photos(tmp_path):
    rep = cs.check(dataset(tmp_path), min_setup_good=20, min_test_good=30, min_test_defect=20)
    assert {"only 3 setup good photos (need at least 20)", "only 3 test good photos (need at least 30)",
            "only 3 test defect photos (need at least 20)"} <= set(rep.errors)


def test_warnings_do_not_fail(tmp_path):
    rep = run(dataset(tmp_path, edit=_set(4, annotator2="")))
    assert rep.ok and any("two annotators" in w for w in rep.warnings)


def test_missing_metadata(tmp_path):
    assert not cs.check(tmp_path / "nope.csv").ok
