"""Shared image preprocessing. Owner: P1.

ONE function, preprocess(), feeds both memory-bank fitting and scoring. Fit and score must see
identically prepared crops, or every score shifts and the thresholds mean nothing (failure #4).

Steps: decode -> find the gray card -> normalise white balance and brightness to it ->
crop the locked ROI -> (optional) align to the product template -> (optional) CLAHE -> resize.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ...schemas.batch import RoiTemplate
from ..capture.config import CaptureConfig


@dataclass
class Card:
    box: tuple[int, int, int, int]  # x, y, w, h in image pixels
    mean_bgr: np.ndarray  # mean of each channel on the card
    std: float  # texture on the card (a real card is flat)
    clipped: bool  # overexposed: normalisation is impossible


def decode(frame: bytes) -> np.ndarray | None:
    """JPEG/PNG bytes -> BGR uint8 image, or None. Never raises."""
    if not frame:
        return None
    try:
        img = cv2.imdecode(np.frombuffer(frame, dtype=np.uint8), cv2.IMREAD_COLOR)
    except cv2.error:
        return None
    if img is None or img.ndim != 3 or min(img.shape[:2]) < 32:
        return None
    return img


def _scale_box(box: tuple[int, int, int, int], ref: tuple[int, int], img: np.ndarray) -> tuple[int, int, int, int]:
    """A box in reference-photo pixels -> the same box in this image's pixels."""
    h, w = img.shape[:2]
    sx, sy = w / ref[0], h / ref[1]
    x, y, bw, bh = box
    x0, y0 = int(round(x * sx)), int(round(y * sy))
    x1, y1 = int(round((x + bw) * sx)), int(round((y + bh) * sy))
    x0, y0 = max(0, min(x0, w - 1)), max(0, min(y0, h - 1))
    x1, y1 = max(x0 + 1, min(x1, w)), max(y0 + 1, min(y1, h))
    return x0, y0, x1 - x0, y1 - y0


def _card_stats(img: np.ndarray, box: tuple[int, int, int, int], cfg: CaptureConfig) -> Card:
    x, y, w, h = box
    patch = img[y:y + h, x:x + w]
    inner = patch[h // 6: h - h // 6, w // 6: w - w // 6] if min(w, h) >= 12 else patch  # avoid edges
    mean = inner.reshape(-1, 3).mean(axis=0)
    std = float(cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY).std())
    clipped = bool(mean.max() >= cfg.card_clip_level)
    return Card(box=box, mean_bgr=mean, std=std, clipped=clipped)


def find_gray_card(img: np.ndarray, cfg: CaptureConfig, roi: RoiTemplate | None) -> Card | None:
    """The fixed card box from setup if configured, else a search for a flat, colourless patch
    outside the ROI. Returns None when no plausible card is visible (never guess)."""
    if cfg.card_box is not None:
        ref = (roi.ref_width, roi.ref_height) if roi else (img.shape[1], img.shape[0])
        card = _card_stats(img, _scale_box(cfg.card_box, ref, img), cfg)
        if card.std > cfg.card_max_std:
            return None  # covered by a hand or the item
        spread = float(card.mean_bgr.max() - card.mean_bgr.min())
        if spread > 60 and not card.clipped:
            return None  # strongly coloured: not the gray card
        return card

    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    k = max(5, (min(h, w) // 100) | 1)
    mean = cv2.blur(gray, (k, k))
    local_std = np.sqrt(np.maximum(cv2.blur(gray * gray, (k, k)) - mean * mean, 0))
    cand = (hsv[..., 1] < 30) & (hsv[..., 2] > 40) & (hsv[..., 2] < 250) & (local_std < 5)
    if roi is not None:
        rx, ry, rw, rh = _scale_box((roi.x, roi.y, roi.w, roi.h), (roi.ref_width, roi.ref_height), img)
        cand[ry:ry + rh, rx:rx + rw] = False  # the card is never inside the inspection region
    cand = cv2.morphologyEx(cand.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    best = None
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if not (0.002 * h * w <= area <= 0.08 * h * w):
            continue
        if not (0.5 <= bw / bh <= 2.0) or area / (bw * bh) < 0.8:
            continue
        if best is None or area > best[4]:
            best = (x, y, bw, bh, area)
    if best is None:
        return None
    return _card_stats(img, tuple(int(v) for v in best[:4]), cfg)


def normalise_to_card(img: np.ndarray, card: Card, cfg: CaptureConfig) -> np.ndarray:
    """Per-channel gain so the card becomes neutral gray at cfg.card_target."""
    gains = cfg.card_target / np.maximum(card.mean_bgr, 1.0)
    out = img.astype(np.float32) * gains.reshape(1, 1, 3)
    return np.clip(out, 0, 255).astype(np.uint8)


def roi_box(img: np.ndarray, roi: RoiTemplate | None) -> tuple[int, int, int, int]:
    if roi is None:
        return 0, 0, img.shape[1], img.shape[0]
    return _scale_box((roi.x, roi.y, roi.w, roi.h), (roi.ref_width, roi.ref_height), img)


def crop(img: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = box
    return img[y:y + h, x:x + w]


def preprocess(roi_img: np.ndarray, cfg: CaptureConfig) -> np.ndarray:
    """Normalised, aligned ROI crop -> RGB float32 HxWx3 in [0, 1] at cfg.input_size.
    The single shared step before the network, for fitting AND scoring."""
    img = roi_img
    if cfg.use_clahe:
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        lab[..., 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[..., 0])
        img = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    img = cv2.resize(img, (cfg.input_size, cfg.input_size), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
