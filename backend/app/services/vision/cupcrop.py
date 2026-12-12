"""Automatic item crop for hand-held photos (no fixed rig). Owner: P1.

The locked ROI assumes a fixed camera and a tape outline. Photos taken by hand put the item
anywhere in the frame, at any size, on different surfaces. PatchCore scores every patch it
sees, so a loose crop measures the table as much as the item. This step finds the item and
crops a square box around it, so the same rule decides what the network sees for setup
samples, calibration, test and live scans.

Detection (tuned for a dark-bodied item on a lighter surface, such as the black paper cup):
  1. work on a copy scaled to WORK_SIDE on its long side
  2. dark mask: V (HSV) below min(dark_max_v, dark_rel x the frame's median V)
     (the relative cut keeps working in under-exposed photos, where the whole frame is dark)
  3. close (fills the bright ridges of a corrugated wall), open (drops thin texture)
  4. connected components of at least min_area_frac of the frame; components that span the
     frame's width or touch three borders are backdrops, not items
  5. the item = the component with the largest area x centrality
  6. box = its bounding box, grown by pad x its long side on every side (to include the white
     rim, inside and base), made square around its centre, clipped to the frame

No component -> None: the gate records "cup" = fail and the photo is NOT inspected (never PASS).
"""

from __future__ import annotations

import cv2
import numpy as np

WORK_SIDE = 320
LIGHT_MAX_S = 50  # the item's white rim, inside and base: almost colourless...
LIGHT_V_FACTOR = 2.0  # ...and at least this many times brighter than the dark cut
TOUCH_MARGIN = 0.10  # a light part counts when it reaches within 10% of the body's box
GROW_X = 0.3  # light parts may widen the box by at most 30% of the body's width on each side...
GROW_Y = 0.9  # ...and lengthen it by at most 90% of its longer side (seen from above, only the
#   bottom of an upright cup is dark, and its opening is about as tall as the cup is wide)


def _with_light_parts(small: np.ndarray, v: np.ndarray, cut: float, box: tuple[int, int, int, int],
                      k: int, min_area_frac: float) -> tuple[int, int, int, int]:
    """Grow the dark body's box by the light, colourless parts that touch it (rim, inside,
    base), looking only inside a window of GROW_X / GROW_Y x the body's size around it: a white
    backdrop that touches the rim can then stretch the box to the window's edge, never further."""
    h, w = v.shape
    s = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)[..., 1]
    x, y, bw, bh = box
    gx, gy = GROW_X * bw, GROW_Y * max(bw, bh)
    wx0, wy0 = max(0, int(x - gx)), max(0, int(y - gy))
    wx1, wy1 = min(w, int(x + bw + gx)), min(h, int(y + bh + gy))
    light = ((s < LIGHT_MAX_S) & (v > LIGHT_V_FACTOR * cut)).astype(np.uint8)
    window = np.zeros_like(light)
    window[wy0:wy1, wx0:wx1] = 1
    light = cv2.morphologyEx(light & window, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    mx, my = TOUCH_MARGIN * bw, TOUCH_MARGIN * bh
    x0, y0, x1, y1 = x, y, x + bw, y + bh
    n, _, stats, _ = cv2.connectedComponentsWithStats(light, connectivity=8)
    for i in range(1, n):
        lx, ly, lw, lh, area = (int(t) for t in stats[i])
        if area < 0.1 * min_area_frac * h * w:
            continue
        touches = lx <= x + bw + mx and lx + lw >= x - mx and ly <= y + bh + my and ly + lh >= y - my
        if touches:
            x0, y0, x1, y1 = min(x0, lx), min(y0, ly), max(x1, lx + lw), max(y1, ly + lh)
    return x0, y0, x1 - x0, y1 - y0


def find_item(img_bgr: np.ndarray, *, dark_max_v: int, dark_rel: float, min_area_frac: float,
              pad: float) -> tuple[int, int, int, int] | None:
    """(x, y, w, h) of the square crop around the item in img_bgr pixels, or None."""
    h0, w0 = img_bgr.shape[:2]
    f = WORK_SIDE / max(h0, w0)
    small = cv2.resize(img_bgr, (max(1, round(w0 * f)), max(1, round(h0 * f))), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    v = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)[..., 2]
    cut = min(float(dark_max_v), dark_rel * float(np.median(v)))
    dark = (v < cut).astype(np.uint8)
    k = max(3, (min(h, w) // 40) | 1)
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    dark = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, _, stats, cents = cv2.connectedComponentsWithStats(dark, connectivity=8)
    best, best_score = None, 0.0
    for i in range(1, n):
        x, y, bw, bh, area = (int(s) for s in stats[i])
        if area < min_area_frac * h * w or bw >= 0.95 * w:
            continue
        borders = (x == 0) + (y == 0) + (x + bw >= w) + (y + bh >= h)
        if borders >= 3:
            continue
        cx, cy = cents[i]
        d = np.hypot((cx - w / 2) / (w / 2), (cy - h / 2) / (h / 2)) / np.sqrt(2)
        score = area * (1.0 - d) ** 2
        if score > best_score:
            best, best_score = (x, y, bw, bh), score
    if best is None:
        return None
    best = _with_light_parts(small, v, cut, best, k, min_area_frac)
    x, y, bw, bh = (v / f for v in best)
    side = max(bw, bh) * (1.0 + 2.0 * pad)
    cx, cy = x + bw / 2, y + bh / 2
    x0, y0 = int(round(cx - side / 2)), int(round(cy - side / 2))
    x1, y1 = int(round(cx + side / 2)), int(round(cy + side / 2))
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w0, x1), min(h0, y1)
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    return x0, y0, x1 - x0, y1 - y0
