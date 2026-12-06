"""Buyer re-scan: the small-sample comparison. Owner: P3. P3 Task 8.

compare(scores, verdicts, cfg, conditions) -> RescanResult      contract 3.3 (rescan.compare)

Not named compare.py on purpose: the contract function is rescan.compare, and a submodule of
the same name would replace that function on the package (the clash that hit report/ and
agents/). services/rescan/__init__.py re-exports compare from here.

The numbers (from the spec pseudocode, P3 Task 8; NOT measured values):
  * p0     expected FAIL rate of shipped goods: settings.RESCAN_P0 (0.030000), never below
           the floor P0_FLOOR = 0.020000
  * alpha  settings.RESCAN_ALPHA (0.050000)
  * shift  the shipped 95th percentile (final-PASS scores only, from the signed manifest);
           by construction at most 5% of shipped scores lie above it: SHIFT_RATE = 0.050000

Outcome rules, in this order:
  1. n < 5 counted items (after damaged ones are excluded)        -> inconclusive, too_few_items
  2. re-scan model differs from the signed manifest's model         -> inconclusive, model_mismatch
  3. an item failed P1's capture gate                               -> inconclusive, conditions_differ
  4. k = FAIL verdicts, p_fail = P(X >= k | n, max(p0, floor))
     m = scores above shipped_p95, p_shift = P(X >= m | n, SHIFT_RATE)  (skipped if p95 is null)
     inconsistent if p_fail < alpha or p_shift < alpha, else consistent

Exact arithmetic: a six-decimal probability is the integer a / 10^6, so
    P(X >= k | n, a/10^6) = sum_{i=k..n} C(n, i) a^i (10^6 - a)^(n-i) / 10^(6n)
is a ratio of Python integers (math.comb). It is compared with alpha exactly, before any
rounding, and only stored as a six-decimal string (ratio6). P(X >= 0) is exactly 1.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from math import comb

from ...schemas.common import SIX_DEC_PATTERN
from ...schemas.rescan_result import RescanResult
from ..trust.bundle_verify import ratio6

MIN_ITEMS = 5
P0_FLOOR = "0.020000"  # spec pseudocode value
SHIFT_RATE = "0.050000"  # spec pseudocode value: the share of shipped scores above p95
ONE = 10**6

Exact = tuple[int, int]  # (numerator, denominator) of a probability, never divided


def micro(p: str) -> int:
    """A six-decimal string as an integer number of millionths ("0.030000" -> 30000)."""
    if not isinstance(p, str) or not re.fullmatch(SIX_DEC_PATTERN, p):
        raise ValueError(f"not a six-decimal string: {p!r}")
    a = int(Decimal(p) * ONE)
    if not 0 <= a <= ONE:
        raise ValueError(f"not a probability: {p}")
    return a


def tail(n: int, p: str, k: int) -> Exact:
    """P(X >= k) for X ~ Binomial(n, p), exactly. k <= 0 gives exactly 1."""
    if n < 0:
        raise ValueError("n must be >= 0")
    if k > n:
        return 0, 1
    a, den = micro(p), ONE**n
    if k <= 0:
        return den, den
    return sum(comb(n, i) * a**i * (ONE - a) ** (n - i) for i in range(k, n + 1)), den


def below(x: Exact, alpha: str) -> bool:
    """x < alpha, exactly (cross-multiplied)."""
    return x[0] * ONE < micro(alpha) * x[1]


def six(x: Exact) -> str:
    return ratio6(*x)


def effective_p0(p0: str) -> str:
    return p0 if micro(p0) >= micro(P0_FLOOR) else P0_FLOOR


def critical_k(n: int, p0: str, alpha: str) -> int | None:
    """The smallest FAIL count that is inconsistent for n items, or None if none is."""
    p = effective_p0(p0)
    return next((k for k in range(1, n + 1) if below(tail(n, p, k), alpha)), None)


def power(n: int, p_true: str, p0: str, alpha: str) -> Exact:
    """P(the FAIL-count check says inconsistent | the true FAIL rate is p_true), exactly:
    sum over the inconsistent k of C(n, k) p_true^k (1 - p_true)^(n - k)."""
    k0 = critical_k(n, p0, alpha)
    if k0 is None:
        return 0, 1
    return tail(n, p_true, k0)  # the inconsistent k are exactly k >= k0 (the tail is monotone)


# ---- the comparison ------------------------------------------------------------------------

@dataclass(frozen=True)
class RescanConfig:
    batch_id: str
    bundle_model_version: str  # from the signed manifest
    shipped_p95: str | None  # signed manifest shipped_scores.p95 (final-PASS only); None: no shift check
    p0: str  # settings.RESCAN_P0
    alpha: str  # settings.RESCAN_ALPHA


@dataclass(frozen=True)
class Conditions:
    model_version: str  # the model the re-scan actually used
    gate_ok: bool  # every counted item passed P1's capture gate
    items_excluded: int = 0  # marked damaged in transit by the buyer: not scored, not counted
    warnings: list[str] = field(default_factory=list)  # lighting, camera: shown, never decisive


def compare(scores: list[str], verdicts: list[str], cfg: RescanConfig, conditions: Conditions) -> RescanResult:
    """Contract 3.3. scores and verdicts are for the counted items only (damaged ones excluded)."""
    if len(scores) != len(verdicts):
        raise ValueError("one verdict per score")
    n = len(scores)
    k = sum(1 for v in verdicts if v == "fail")
    m = None if cfg.shipped_p95 is None else sum(1 for s in scores if Decimal(s) > Decimal(cfg.shipped_p95))
    base = dict(batch_id=cfg.batch_id, items_scanned=n, items_excluded=conditions.items_excluded,
                fail_count=k, shifted_count=m, alpha=cfg.alpha, p0=effective_p0(cfg.p0),
                shipped_p95=cfg.shipped_p95, model_version=conditions.model_version,
                bundle_model_version=cfg.bundle_model_version,
                condition_warnings=list(conditions.warnings))

    reason = ("too_few_items" if n < MIN_ITEMS else
              "model_mismatch" if conditions.model_version != cfg.bundle_model_version else
              "conditions_differ" if not conditions.gate_ok else None)
    if reason:
        return RescanResult(outcome="inconclusive", reason=reason, p_fail=None, p_shift=None, **base)

    p_fail = tail(n, effective_p0(cfg.p0), k)  # k = 0: exactly 1
    p_shift = None if m is None else tail(n, SHIFT_RATE, m)  # m = 0: exactly 1
    inconsistent = below(p_fail, cfg.alpha) or (p_shift is not None and below(p_shift, cfg.alpha))
    return RescanResult(outcome="inconsistent" if inconsistent else "consistent", reason=None,
                        p_fail=six(p_fail), p_shift=None if p_shift is None else six(p_shift), **base)
