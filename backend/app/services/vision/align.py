"""Align the ROI crop to the product template. Owner: P1.

Position shifts raise false alarms in PatchCore, so the crop is warped onto the template with a
similarity transform estimated from ORB features. Uniform products have too few features: then
the crop is used as cropped (the locked outline already places the item) and aligned=False is
recorded, never treated as a failure.
"""

from __future__ import annotations

import cv2
import numpy as np


def align_to_template(crop: np.ndarray, template: np.ndarray | None, min_matches: int = 12) -> tuple[np.ndarray, bool]:
    """Return (aligned crop, True) or (crop unchanged, False)."""
    if template is None:
        return crop, False
    h, w = template.shape[:2]
    work = cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA) if crop.shape[:2] != (h, w) else crop
    orb = cv2.ORB_create(nfeatures=1000)
    g1 = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    g2 = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    k1, d1 = orb.detectAndCompute(g1, None)
    k2, d2 = orb.detectAndCompute(g2, None)
    if d1 is None or d2 is None or len(k1) < min_matches or len(k2) < min_matches:
        return work, False
    matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d1, d2)
    if len(matches) < min_matches:
        return work, False
    matches = sorted(matches, key=lambda m: m.distance)[: max(min_matches, len(matches) // 2)]
    src = np.float32([k1[m.queryIdx].pt for m in matches])
    dst = np.float32([k2[m.trainIdx].pt for m in matches])
    M, inliers = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=3.0)
    if M is None or inliers is None or int(inliers.sum()) < min_matches:
        return work, False
    scale = float(np.sqrt(abs(np.linalg.det(M[:, :2]))))
    if not 0.8 <= scale <= 1.25:  # an implausible warp is worse than none
        return work, False
    return cv2.warpAffine(work, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE), True
