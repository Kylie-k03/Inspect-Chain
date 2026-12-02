"""P1 Task 3: preprocessing, quality gate and glare, on synthetic rig photos."""

from __future__ import annotations

from decimal import Decimal

import cv2
import numpy as np
import pytest

from backend.app.services.capture.quality_gate import MSG, quality_gate, run_gate
from backend.app.services.vision.align import align_to_template
from backend.app.services.vision.glare import glare_mask, glare_share
from backend.app.services.vision.measure import six
from backend.app.services.vision.preprocess import crop, decode, preprocess, roi_box
from tests.p1.synth import jpeg, make_scene, product


def gate(img=None, pc=None, **scene):
    return run_gate(jpeg(img if img is not None else make_scene(**scene)), pc or product())


def test_good_photo_passes_every_check():
    d = gate()
    r = d.result
    assert r.ok and r.messages == []
    assert set(r.checks.values()) == {"pass"}
    assert Decimal(r.lighting_score) > Decimal("0.95") and Decimal(r.sharpness) > 60
    assert r.glare_pct == "0.000000"


@pytest.mark.parametrize("scene, check, message", [
    ({"brightness": 0.3}, "brightness", MSG["too_dark"]),
    ({"brightness": 2.0}, "brightness", MSG["too_bright"]),
    ({"cast": (1.3, 1.0, 0.8)}, "colour_cast", MSG["colour_cast"]),
    ({"blur": 31}, "sharpness", MSG["sharpness"]),
    ({"shadow": True}, "shadow", MSG["shadow"]),
    ({"glare_frac": 0.25}, "glare", MSG["glare"]),
])
def test_each_problem_gives_its_instruction(scene, check, message):
    r = gate(**scene).result
    assert not r.ok and r.checks[check] == "fail" and message in r.messages


def test_one_message_per_failed_check():
    r = gate(brightness=0.3, blur=31).result
    assert len(r.messages) == len(set(r.messages)) == sum(v == "fail" for v in r.checks.values())


@pytest.mark.parametrize("scene, check", [({"hide_card": True}, "gray_card"), ({"brightness": 2.4}, "clipped")])
def test_card_problems_stop_early_and_never_guess(scene, check):
    r = gate(**scene).result
    assert not r.ok and r.checks == {check: "fail"} and r.messages == [MSG[check]]


def test_card_is_found_by_search_when_no_fixed_box():
    assert gate(pc=product(card_box=False)).result.ok
    assert gate(pc=product(card_box=False), hide_card=True).result.checks == {"gray_card": "fail"}


@pytest.mark.parametrize("bad", [b"", b"not an image at all", b"\xff\xd8\xff" + b"\x00" * 100,
                                 jpeg(np.zeros((8, 8, 3), np.uint8))])
def test_unreadable_photos_never_raise(bad):
    r = run_gate(bad, product()).result
    assert not r.ok and r.checks == {"decode": "fail"}
    assert quality_gate(bad, "NO-SUCH-PRODUCT").ok is False  # contract function, unknown product


def test_normalisation_removes_lighting_differences():
    pc = product()
    dim, bright = gate(make_scene(3, brightness=0.75)), gate(make_scene(3, brightness=1.25))
    raw = np.abs(crop(dim.image, roi_box(dim.image, pc.roi)).astype(int)
                 - crop(bright.image, roi_box(bright.image, pc.roi)).astype(int)).mean()
    norm = np.abs(dim.roi.astype(int) - bright.roi.astype(int)).mean()
    assert raw > 40 and norm < 6, (raw, norm)


def test_normalisation_removes_colour_cast():
    neutral, tinted = gate(make_scene(4)), gate(make_scene(4, cast=(1.15, 1.0, 0.9)))
    assert np.abs(neutral.roi.astype(int) - tinted.roi.astype(int)).mean() < 6


def test_glare_mask_ignores_speckles_and_respects_the_baseline():
    pc = product()
    roi = gate().roi.copy()
    rng = np.random.default_rng(0)
    ys, xs = rng.integers(0, roi.shape[0], 200), rng.integers(0, roi.shape[1], 200)
    roi[ys, xs] = 255  # isolated bright pixels: texture, not glare
    assert not glare_mask(roi, pc.config).any()
    cv2.circle(roi, (240, 240), 60, (255, 255, 255), -1)  # a real reflection
    mask = glare_mask(roi, pc.config)
    share = 100 * mask.mean()
    assert 4 < share < 6
    assert glare_share(mask, Decimal("2.0")) == pytest.approx(share - 2.0)
    assert glare_share(mask, Decimal("50")) == 0.0


def test_preprocess_is_the_same_for_fit_and_score():
    d = gate()
    a, b = preprocess(d.roi, product().config), preprocess(d.roi.copy(), product().config)
    assert a.shape == (224, 224, 3) and a.dtype == np.float32 and 0.0 <= a.min() and a.max() <= 1.0
    assert np.array_equal(a, b)


def test_alignment_recovers_a_shifted_printed_item():
    template = gate(make_scene(5, printed=True)).roi
    shifted = gate(make_scene(5, printed=True, item_shift=(6, 4))).roi
    out, ok = align_to_template(shifted, template)
    assert ok
    before = np.abs(shifted.astype(int) - template.astype(int)).mean()
    after = np.abs(out.astype(int) - template.astype(int)).mean()
    assert after < before


@pytest.mark.parametrize("item", ["flat", "periodic weave"])
def test_alignment_gives_up_without_distinct_features(item):
    """Uniform or purely repeating surfaces: no trustworthy warp, so aligned=False (not a failure)."""
    if item == "flat":
        a = b = np.full((200, 200, 3), 140, np.uint8)
    else:
        a, b = gate(make_scene(5)).roi, gate(make_scene(5, item_shift=(6, 4))).roi
    out, ok = align_to_template(b, a)
    assert not ok and out.shape == a.shape


def test_measurements_become_six_decimal_strings():
    assert six(0.3125) == "0.312500" and six(-0.1) == "0.000000"
    with pytest.raises(ValueError):
        six(float("nan"))


def test_decode_rejects_tiny_images():
    assert decode(jpeg(np.zeros((10, 10, 3), np.uint8))) is None
