"""Glare: bright, colourless blobs that hide the surface. Owner: P1.

glare_mask() marks pixels that are very bright AND almost colourless AND part of a blob big
enough to be a reflection (isolated bright pixels are texture, not glare). The product's own
baseline (a white or shiny product is "glare-like" everywhere) is subtracted from the share.

The detector then scores only the unmasked area (masked_score in patchcore.py): glare can
neither hide nor create a defect. If too much is masked, the scan locks with "tilt the item".
"""

from __future__ import annotations

from decimal import Decimal

import cv2
import numpy as np

from ..capture.config import CaptureConfig


def glare_mask(roi_bgr: np.ndarray, cfg: CaptureConfig) -> np.ndarray:
    """Boolean mask (H x W) of glare pixels in the ROI crop."""
    hsv = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2HSV)
    cand = ((hsv[..., 2] >= cfg.glare_v_min) & (hsv[..., 1] <= cfg.glare_s_max)).astype(np.uint8)
    if not cand.any():
        return np.zeros(cand.shape, dtype=bool)
    min_area = max(4, int(cfg.glare_min_blob_frac * cand.size))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=8)
    keep = np.zeros(n, dtype=bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= min_area
    return keep[labels]


def glare_share(mask: np.ndarray, baseline_pct: Decimal) -> float:
    """Percent of the ROI covered by glare, minus the product's baseline, never below zero."""
    raw = 100.0 * float(mask.mean()) if mask.size else 0.0
    return max(0.0, raw - float(baseline_pct))
