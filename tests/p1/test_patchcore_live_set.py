"""scripts/patchcore_cups.py --set live: the live-rig product (P-03) uses its own dataset, eval and
work folders; the default (photos, P-02) is unchanged; P-02-only commands are refused for live.
No model is trained here."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]


def _cups():
    spec = importlib.util.spec_from_file_location("patchcore_cups_live", ROOT / "scripts" / "patchcore_cups.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_default_photos_set_is_unchanged():
    c = _cups()
    c.use_set("photos")
    assert c.SET == "photos" and c.PREFIX == ""
    assert c.OUT == ROOT / "eval" / "patchcore" and c.WORK == ROOT / "data" / "patchcore_cups"
    assert c.PRODUCT_NAME == "Paper cup (black ripple wall)"
    assert c._dir("setup_good") == ROOT / "dataset" / "setup_good"
    assert c._roi() == c.ROI == {"x": 0, "y": 0, "w": 960, "h": 1280, "ref_width": 960, "ref_height": 1280}
    assert "eval/patchcore/thresholds.json" in c.RULE_SOURCE


def test_live_set_uses_its_own_folders_and_keeps_p02_paths():
    c = _cups()
    c.use_set("live")
    assert c.SET == "live"
    assert c.OUT == ROOT / "eval" / "patchcore_live" and c.WORK == ROOT / ".work" / "patchcore_live"
    assert c.PRODUCT_NAME == "Paper cup (live rig)"
    assert c.TEST_TITLE == "Development, live rig, not independent: same physical cups across sets"
    assert "eval/patchcore_live/thresholds.json" in c.RULE_SOURCE
    for s in c.SPLITS:
        assert c._dir(s) == ROOT / "dataset" / f"live_{s}"
    # P-02's files are still where they were (read by compare, never written)
    assert c.P02_OUT == ROOT / "eval" / "patchcore" and c.P02_WORK == ROOT / "data" / "patchcore_cups"
    assert c.B2_FILE == ROOT / "eval" / "patchcore" / "thresholds_b2.json"
    # same capture settings as P-02
    assert c.CAPTURE == {"gray_card": "off", "item_crop": True, "align": False, "min_shadow_ratio": 0.0,
                         "min_sharpness": 1.0, "input_size": 224}


@pytest.mark.parametrize("cmd", ["dedup-test", "dryrun", "freeze-b2", "apply-b2", "restore-b"])
def test_photos_only_commands_are_refused_for_live(cmd):
    c = _cups()
    with pytest.raises(SystemExit, match="photos product"):
        c.main(["--set", "live", cmd])
    assert c.SET == "photos"  # refused before anything was switched


def test_live_roi_is_the_whole_live_frame(tmp_path, monkeypatch):
    c = _cups()
    c.use_set("live")
    monkeypatch.setattr(c, "DATASET", tmp_path)
    d = tmp_path / "live_setup_good"
    d.mkdir()
    cv2.imwrite(str(d / "a.jpg"), np.zeros((1920, 1080, 3), np.uint8))
    assert c._files("setup_good") == [d / "a.jpg"]
    assert c._roi() == {"x": 0, "y": 0, "w": 1080, "h": 1920, "ref_width": 1080, "ref_height": 1920}


def test_live_freeze_and_test_guards_are_separate_from_p02(tmp_path, monkeypatch):
    c = _cups()
    c.use_set("live")
    monkeypatch.setattr(c, "OUT", tmp_path)
    # P-02's frozen file exists, but the live set never reads it
    assert (c.P02_OUT / "thresholds.json").exists()
    with pytest.raises(SystemExit, match="is missing: run `freeze` first"):
        c.load_frozen()
    (tmp_path / "thresholds.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="frozen; no more tuning"):
        c.cmd_freeze(argparse.Namespace(method="B"))
    assert c._tags() == {}  # live frames have no tags file


def test_compare_runs_only_for_live():
    c = _cups()
    with pytest.raises(SystemExit, match="compare is for --set live"):
        c.cmd_compare(argparse.Namespace(scratch=""))
