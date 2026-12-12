"""Quality gate: reject bad images with a clear instruction instead of scoring them. Owner: P1.

quality_gate(frame, product_id) -> GateResult. NEVER raises on a bad image.

Order (first two stop early because nothing after them can be trusted):
  photo unreadable                      -> "The photo could not be read: capture again"
  gray card missing / covered           -> "Gray card not visible: keep it in its corner"
  gray card overexposed                 -> "Too bright: the gray card is washed out"
then every remaining check adds one message when it fails:
  sharpness (variance of the Laplacian on the ROI), brightness range (card), colour cast (card),
  heavy shadow across the ROI, glare share over the ROI (after the product baseline).
With gray_card "off" the card steps and checks are skipped (and left out of the result). With
item_crop on, the item is found inside the ROI and the checks run on its crop; no item found ->
"Item not found" and the photo is not inspected.
Alignment never fails the gate; whether it succeeded is recorded.

Messages tell the operator what to fix, never that they did something wrong.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ...schemas.detection import GateResult
from ..capture import config as capture_config
from ..capture.config import ProductCapture
from ..vision.cupcrop import find_item
from ..vision.glare import glare_mask, glare_share
from ..vision.measure import six
from ..vision.preprocess import Card, crop, decode, find_gray_card, normalise_to_card, roi_box

MSG = {
    "decode": "The photo could not be read: capture again",
    "gray_card": "Gray card not visible: keep it in its corner of the frame",
    "clipped": "Too bright: the gray card is washed out. Lower the light or move it away",
    "sharpness": "Hold still or wipe the lens: the photo is blurred",
    "too_dark": "Too dark: add light or move closer to the lamp",
    "too_bright": "Too bright: lower the light or move it away",
    "colour_cast": "Colour cast: check the light (use the white lamp, not coloured light)",
    "shadow": "Shadow across the item: move your hand or the light",
    "glare": "Glare over the item: tilt the item or the lamp",
    "item_found": "Item not found: put the item in the middle of the frame on a plain, lighter surface",
}


@dataclass
class GateDetail:
    """Gate result plus the intermediate images the detector reuses (no second decode)."""

    result: GateResult
    image: np.ndarray | None = None  # decoded frame
    normalised: np.ndarray | None = None  # card-normalised frame
    roi: np.ndarray | None = None  # normalised ROI crop
    glare: np.ndarray | None = None  # glare mask over the ROI
    card: Card | None = None


def _fail_early(check: str) -> GateDetail:
    return GateDetail(GateResult(ok=False, messages=[MSG[check]], checks={check: "fail"},
                                 lighting_score="0.000000", sharpness="0.000000"))


def lighting_score(card: Card, target: int) -> float:
    """1.0 when the card sits exactly at the target level, falling towards 0 as it drifts."""
    level = float(card.mean_bgr.mean())
    return max(0.0, 1.0 - abs(level - target) / target)


def frame_lighting_score(img: np.ndarray, target: int) -> float:
    """Without a gray card: the same formula on the whole frame's mean gray level. A proxy for
    exposure only (the item's own colour moves it too), used when gray_card is "off"."""
    level = float(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).mean())
    return max(0.0, 1.0 - abs(level - target) / target)


def run_gate(frame: bytes, pc: ProductCapture) -> GateDetail:
    cfg = pc.config
    img = decode(frame)
    if img is None:
        return _fail_early("decode")

    checks: dict[str, str] = {"decode": "pass"}
    messages: list[str] = []

    def check(name: str, ok: bool, msg_key: str | None = None) -> None:
        checks[name] = "pass" if ok else "fail"
        if not ok:
            messages.append(MSG[msg_key or name])

    card = None
    if cfg.gray_card == "off":
        # no card: nothing to normalise to, and no card-based checks are claimed
        norm = img
        lighting = frame_lighting_score(img, cfg.card_target)
    else:
        card = find_gray_card(img, cfg, pc.roi)
        if card is None:
            return _fail_early("gray_card")
        if card.clipped:
            return _fail_early("clipped")
        checks.update({"gray_card": "pass", "clipped": "pass"})

        light = float(card.mean_bgr.mean()) / 255.0
        checks["brightness"] = "pass"
        if light < cfg.min_light:
            checks["brightness"] = "fail"
            messages.append(MSG["too_dark"])
        elif light > cfg.max_light:
            checks["brightness"] = "fail"
            messages.append(MSG["too_bright"])

        cast = float((card.mean_bgr.max() - card.mean_bgr.min()) / max(card.mean_bgr.mean(), 1.0))
        check("colour_cast", cast <= cfg.max_cast)
        norm = normalise_to_card(img, card, cfg)
        lighting = lighting_score(card, cfg.card_target)

    roi = crop(norm, roi_box(norm, pc.roi))
    if cfg.item_crop:
        box = find_item(roi, dark_max_v=cfg.crop_dark_max_v, dark_rel=cfg.crop_dark_rel,
                        min_area_frac=cfg.crop_min_area_frac, pad=cfg.crop_pad)
        if box is None:  # not inspected: nothing after this can be trusted
            checks["item_found"] = "fail"
            return GateDetail(GateResult(ok=False, messages=[*messages, MSG["item_found"]], checks=checks,
                                         lighting_score=six(lighting), sharpness="0.000000"),
                              image=img, normalised=norm, card=card)
        checks["item_found"] = "pass"
        roi = crop(roi, box)
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    check("sharpness", sharp >= cfg.min_sharpness)

    h, w = gray.shape
    quads = [gray[:h // 2, :w // 2], gray[:h // 2, w // 2:], gray[h // 2:, :w // 2], gray[h // 2:, w // 2:]]
    means = [float(q.mean()) for q in quads if q.size]
    shadow_ratio = min(means) / max(max(means), 1.0) if means else 1.0
    check("shadow", shadow_ratio >= cfg.min_shadow_ratio)

    mask = glare_mask(roi, cfg)
    glare_pct = glare_share(mask, pc.glare_baseline_pct)
    check("glare", glare_pct <= cfg.glare_lock_pct)

    result = GateResult(ok=not messages, messages=messages, checks=checks,
                        lighting_score=six(lighting),
                        sharpness=six(sharp), glare_pct=six(glare_pct), aligned=None)
    return GateDetail(result, image=img, normalised=norm, roi=roi, glare=mask, card=card)


def quality_gate(frame: bytes, product_id: str) -> GateResult:
    """Contract function (Section 3.3)."""
    try:
        return run_gate(frame, capture_config.load(product_id)).result
    except Exception:  # noqa: BLE001 - the gate must never raise on a bad image
        return _fail_early("decode").result
