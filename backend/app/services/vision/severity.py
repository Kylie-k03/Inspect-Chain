"""Defect area for severity (C-050). Owner: P1.

The anomaly map says WHERE an item differs (about a 28 x 28 patch grid, smoothed), but it is far
too coarse to say HOW BIG a defect is: a 5 px tear lights up whole patches. So:

  1. locate: connected areas of the map above `cut` (PASS threshold, and a share of the peak)
  2. measure: inside each area (slightly widened), count the pixels of the network input whose
     colour is outside what the good samples show: max over R, G, B of |x - mean| / std > K
     (mean and std from every pixel of the setup samples, stored with the model)
  3. if no pixel stands out (a texture-only defect such as a crease), the area's own size is
     used: an over-estimate, never an under-estimate

Areas are % of the ROI. scripts/eval.py compares them with labelled areas.
"""

from __future__ import annotations

import cv2
import numpy as np

K_STD = 3.5
MIN_BLOB_PX = 4
WIDEN_PX = 6


def colour_stats(images: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """images: (N, S, S, 3) float RGB in [0, 1] -> per-channel mean and std of all pixels."""
    flat = images.reshape(-1, 3).astype(np.float64)
    return flat.mean(axis=0).astype(np.float32), np.maximum(flat.std(axis=0), 1e-3).astype(np.float32)


def measure(amap: np.ndarray, cut: float, glare: np.ndarray | None, x: np.ndarray | None,
            mean: np.ndarray | None, std: np.ndarray | None, min_area_frac: float = 0.001
            ) -> list[tuple[tuple[int, int, int, int], float]]:
    """[(box in map pixels, area % of ROI)], largest first."""
    hot = amap > cut
    if glare is not None:
        hot &= ~glare
    n, labels, stats, _ = cv2.connectedComponentsWithStats(hot.astype(np.uint8), connectivity=8)
    total = amap.size
    odd = None
    if x is not None and mean is not None and std is not None:
        z = np.abs(x - mean.reshape(1, 1, 3)) / std.reshape(1, 1, 3)
        odd = (z.max(axis=2) > K_STD).astype(np.uint8)
        if glare is not None:
            odd[glare] = 0
        m, lab, st, _ = cv2.connectedComponentsWithStats(odd, connectivity=8)
        keep = np.zeros(m, bool)
        keep[1:] = st[1:, cv2.CC_STAT_AREA] >= MIN_BLOB_PX
        odd = keep[lab]
    kernel = np.ones((2 * WIDEN_PX + 1, 2 * WIDEN_PX + 1), np.uint8)
    out = []
    for i in range(1, n):
        bx, by, bw, bh, area = (int(v) for v in stats[i])
        if area < min_area_frac * total:
            continue
        px = area
        if odd is not None:
            zone = cv2.dilate((labels == i).astype(np.uint8), kernel).astype(bool)
            inside = int(np.count_nonzero(odd & zone))
            if inside:
                px = inside
        out.append(((bx, by, bw, bh), 100.0 * px / total))
    return sorted(out, key=lambda r: -r[1])
