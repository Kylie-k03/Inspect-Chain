"""Held-out calibration and verdict bands (P1 Task 4). Owner: P1.

Each setup sample is scored against the memory bank WITHOUT any of its own patches (every bank
row remembers which sample it came from, so holding a sample out is a slice, not a rebuild),
with the same scoring rule as a scan. The bank minus one sample's rows covers that sample's
area a little less well than a fresh coreset would, so held-out scores err slightly HIGH: the
thresholds lean towards fewer false FAILs, and there is no leakage either way.

    PASS threshold   = max held-out score + margin      margin = max(5% of spread, 2% of max)
    UNSURE threshold = PASS threshold + band            band   = max(50% of spread, 10% of max)

The floors are relative to the score scale, so margin and band are never zero and
pass < unsure always holds. Thresholds start "provisional"; every calibration is kept.

band(score, pass, unsure):  score <= pass -> "pass";  pass < score <= unsure -> "unsure";
score > unsure -> "fail". Equality goes to the LOWER (better) band. Compared as Decimal.
"""

from __future__ import annotations

from decimal import Decimal

import numpy as np

from ...core.errors import DomainError
from ...schemas.common import utc_now_ms
from ...schemas.detection import Thresholds
from .measure import six
from .patchcore import Bank, anomaly_maps, masked_score

MIN_SAMPLES = 10
MIN_MARGIN_REL = 0.02  # of the largest held-out score
MIN_BAND_REL = 0.10
NEAR_IDENTICAL_REL = 0.01  # spread below 1% of the scale: thresholds are not meaningful


def heldout_scores(features: np.ndarray, bank: Bank, glare_masks: list[np.ndarray | None] | None = None) -> list[float]:
    """Score sample i against bank rows whose origin != i. features: (N, P, D), same order as
    the samples the bank was built from."""
    n = features.shape[0]
    scores = []
    for i in range(n):
        keep = bank.origin != i
        if not keep.any():
            raise DomainError("TOO_FEW_SAMPLES", "the memory bank has rows from only one sample")
        amap = anomaly_maps(features[i:i + 1], bank.memory[keep], bank.grid, bank.settings.input_size)[0]
        s = masked_score(amap, glare_masks[i] if glare_masks else None)
        scores.append(float(amap.max()) if s is None else s)
    return scores


def thresholds_from(held: list[float], product_id: str, model_version: str) -> Thresholds:
    n = len(held)
    if n < MIN_SAMPLES:
        raise DomainError("TOO_FEW_SAMPLES", f"{n} good samples; at least {MIN_SAMPLES} are needed",
                          {"have": n, "need": MIN_SAMPLES})
    hi, lo = max(held), min(held)
    spread = hi - lo
    scale = max(hi, 1e-6)
    margin = max(0.05 * spread, MIN_MARGIN_REL * scale)
    band_w = max(0.5 * spread, MIN_BAND_REL * scale)
    t_pass = Decimal(six(hi + margin))
    t_unsure = Decimal(six(hi + margin + band_w))
    if not Decimal(0) < t_pass < t_unsure:
        raise DomainError("BAD_SCORE", "calibration produced unordered thresholds")
    warning = None
    if spread < NEAR_IDENTICAL_REL * scale:
        warning = "samples nearly identical: thresholds are not meaningful; add more varied good items"
    return Thresholds(product_id=product_id, model_version=model_version,
                      threshold_pass=f"{t_pass:.6f}", threshold_unsure=f"{t_unsure:.6f}",
                      status="provisional", n_samples=n, heldout_max=six(hi),
                      heldout_median=six(float(np.median(held))), margin=six(margin), band=six(band_w),
                      computed_at=utc_now_ms(), warning=warning)


def band(score: str, threshold_pass: str, threshold_unsure: str) -> str:
    s = Decimal(score)
    if s <= Decimal(threshold_pass):
        return "pass"
    if s <= Decimal(threshold_unsure):
        return "unsure"
    return "fail"
