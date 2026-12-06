"""p-chart for a product's defect rate over batches of different sizes. Owner: P3. P3 Task 9.

pchart(rows, baseline_n=BASELINE_N) -> Chart       pure, exact

Numbers:
  * BASELINE_N = 20 batches: a TEAM CHOICE, not a measured value
  * SIGMAS = 3 and the zero-defect floor 1/(2S): from the spec pseudocode

Rules:
  1. rows with scanned = 0 are left out (never divided by zero); one point per batch_id, the
     latest import; ordered by (signed_at, batch_id)
  2. a segment is a run of consecutive batches with the same model_version: each segment has its
     own baseline, centre line and limits. Rule-set changes are annotated only
  3. baseline = the segment's first min(BASELINE_N, len) batches; F = sum of FAILs,
     S = sum scanned; centre pbar = max(F/S, 1/(2S))
  4. per batch i: p_i = f_i/n_i, sigma_i = sqrt(pbar(1 - pbar)/n_i),
     UCL_i = pbar + 3 sigma_i, LCL_i = max(0, pbar - 3 sigma_i)
  5. signal when p_i > UCL_i, decided WITHOUT a square root, in exact integers:
        p_i - pbar > 0  and  (p_i - pbar)^2 * n_i > 9 * pbar * (1 - pbar)
  6. a segment with fewer than BASELINE_N batches has provisional limits

Everything is an exact fraction of integers until it is written out as a six-decimal string
(ratio6 for rates; UCL and LCL through Decimal.sqrt at 28 digits, for display only: the signal
never depends on the rounded limit). No float anywhere.

The floor keeps the limits from collapsing to zero width when the baseline has no defects. It
does NOT make one defect harmless: with a zero-defect baseline of S = 2000 scans, one FAIL in a
batch of 100 (p = 0.010000) is above UCL = 0.004993 and signals. That is the spec's floor.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction

from pydantic import BaseModel

from ...schemas.common import fmt6
from ..trust.bundle_verify import ratio6

BASELINE_N = 20  # team choice, not measured
SIGMAS = 3  # spec pseudocode


@dataclass(frozen=True)
class ChartRow:
    batch_id: str
    signed_at: str
    scanned: int
    fail: int
    seeded: bool
    model_version: str
    rule_set_version: str | None
    imported_at: str = ""  # several imports of one batch: the latest wins


class Point(BaseModel):
    batch_id: str
    signed_at: str
    scanned: int
    fail: int
    p: str
    ucl: str
    lcl: str
    signal: bool
    seeded: bool
    model_version: str
    rule_set_version: str | None
    segment: int


class Segment(BaseModel):
    model_version: str
    centre: str
    provisional: bool
    baseline_batches: int
    from_batch: str
    to_batch: str


class Annotation(BaseModel):
    after_batch_id: str  # the change takes effect at the next batch
    at_batch_id: str
    kind: str  # "model" | "rules"
    from_version: str | None
    to_version: str | None


class Chart(BaseModel):
    baseline_n: int
    sigmas: int
    segments: list[Segment]
    points: list[Point]
    annotations: list[Annotation]


def _six(x: Fraction) -> str:
    return ratio6(x.numerator, x.denominator)


def _dec(x: Fraction) -> Decimal:
    return Decimal(x.numerator) / Decimal(x.denominator)


def centre(base: list[ChartRow]) -> Fraction:
    """pbar = max(F/S, 1/(2S)) over the baseline batches (all with scanned > 0)."""
    s = sum(r.scanned for r in base)
    return max(Fraction(sum(r.fail for r in base), s), Fraction(1, 2 * s))


def is_signal(fail: int, n: int, pbar: Fraction) -> bool:
    """p > pbar + 3 sqrt(pbar(1-pbar)/n), exactly and without a square root."""
    d = Fraction(fail, n) - pbar
    return d > 0 and d * d * n > SIGMAS * SIGMAS * pbar * (1 - pbar)


def limits(n: int, pbar: Fraction) -> tuple[str, str]:
    """(UCL, LCL) as six-decimal strings, for display."""
    with localcontext() as ctx:
        ctx.prec = 28
        sigma = (_dec(pbar * (1 - pbar)) / n).sqrt()
        c = _dec(pbar)
        return fmt6(c + SIGMAS * sigma), fmt6(max(Decimal(0), c - SIGMAS * sigma))


def _latest(rows: list[ChartRow]) -> list[ChartRow]:
    by_batch: dict[str, ChartRow] = {}
    for r in rows:
        if r.batch_id not in by_batch or r.imported_at > by_batch[r.batch_id].imported_at:
            by_batch[r.batch_id] = r
    return sorted((r for r in by_batch.values() if r.scanned > 0), key=lambda r: (r.signed_at, r.batch_id))


def _segments(rows: list[ChartRow]) -> list[list[ChartRow]]:
    out: list[list[ChartRow]] = []
    for r in rows:
        if out and out[-1][-1].model_version == r.model_version:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def pchart(rows: list[ChartRow], baseline_n: int = BASELINE_N) -> Chart:
    ordered = _latest(rows)
    segments, points = [], []
    for i, seg in enumerate(_segments(ordered)):
        base = seg[:min(baseline_n, len(seg))]
        pbar = centre(base)
        segments.append(Segment(model_version=seg[0].model_version, centre=_six(pbar),
                                provisional=len(seg) < baseline_n, baseline_batches=len(base),
                                from_batch=seg[0].batch_id, to_batch=seg[-1].batch_id))
        for r in seg:
            ucl, lcl = limits(r.scanned, pbar)
            points.append(Point(batch_id=r.batch_id, signed_at=r.signed_at, scanned=r.scanned, fail=r.fail,
                                p=ratio6(r.fail, r.scanned), ucl=ucl, lcl=lcl,
                                signal=is_signal(r.fail, r.scanned, pbar), seeded=r.seeded,
                                model_version=r.model_version, rule_set_version=r.rule_set_version, segment=i))
    annotations = []
    for prev, cur in zip(ordered, ordered[1:]):
        if prev.model_version != cur.model_version:
            annotations.append(Annotation(after_batch_id=prev.batch_id, at_batch_id=cur.batch_id, kind="model",
                                          from_version=prev.model_version, to_version=cur.model_version))
        if prev.rule_set_version != cur.rule_set_version:
            annotations.append(Annotation(after_batch_id=prev.batch_id, at_batch_id=cur.batch_id, kind="rules",
                                          from_version=prev.rule_set_version, to_version=cur.rule_set_version))
    return Chart(baseline_n=baseline_n, sigmas=SIGMAS, segments=segments, points=points, annotations=annotations)
