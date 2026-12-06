"""Quality-history read model for the API and the History screen. Owner: P3. P3 Task 9.

product_history(unit_id, product_id, date_from, date_to) -> HistoryOut

The caller (api/history.py) has already checked the scope: the product is the owner's, or the
batch is the buyer's and this is its product. Rows are read by unit_id AND product_id, so one
unit's history never reaches another.

The chart is drawn over the product's WHOLE history and the window then picks the points, rows
and annotations shown: a window never moves a segment's baseline or its limits. Only the latest
import of a batch counts (a re-export after an amendment replaces the earlier row). Six-decimal
strings and ISO-8601 UTC timestamps; no floats.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ...core.errors import DomainError
from ...db.models_buyer import BatchStatsRow
from ...db.session import SessionLocal
from .spc import BASELINE_N, Annotation, ChartRow, Point, Segment, pchart

SEEDED_LABEL = "SEEDED data present"
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")


class HistoryRow(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    batch_id: str
    signed_at: str
    scanned: int
    pass_: int = Field(alias="pass")
    fail: int
    unsure_resolved: int
    defect_rate: str | None
    defect_mix: dict[str, int]
    model_version: str
    rule_set_version: str | None
    seeded: bool


class HistoryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str
    label: str | None  # "SEEDED data present" when any row shown is seeded
    seeded_rows: int
    real_rows: int
    baseline_n: int
    sigmas: int
    date_from: str | None
    date_to: str | None
    segments: list[Segment]
    points: list[Point]
    annotations: list[Annotation]
    rows: list[HistoryRow]
    defect_mix_total: dict[str, int] = {}  # FAIL items by defect type over the rows shown


def _cell(v: object) -> str:
    """CSV cell; a text value starting like a formula is prefixed with ' (spreadsheet injection)."""
    s = "" if v is None else ("true" if v is True else "false" if v is False else str(v))
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def history_csv(h: HistoryOut) -> str:
    """The rows shown, one per batch, with the chart's p, limits and signal, and one column per
    defect type. Seeded rows say so in the `seeded` column; a first comment line repeats the label."""
    points = {p.batch_id: p for p in h.points}
    types = sorted({t for r in h.rows for t in r.defect_mix})
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    if h.label:
        out.write(f"# {h.label}: seeded rows are illustration values, not real inspections\n")
    w.writerow(["batch_id", "signed_at", "scanned", "pass", "fail", "unsure_resolved", "defect_rate",
                "p", "ucl", "lcl", "signal", "model_version", "rule_set_version", "seeded",
                *[f"fail_{t}" for t in types]])
    for r in h.rows:
        p = points.get(r.batch_id)
        w.writerow([_cell(v) for v in (
            r.batch_id, r.signed_at, r.scanned, r.pass_, r.fail, r.unsure_resolved, r.defect_rate,
            p.p if p else None, p.ucl if p else None, p.lcl if p else None, p.signal if p else None,
            r.model_version, r.rule_set_version, r.seeded, *[r.defect_mix.get(t, 0) for t in types])])
    return out.getvalue()


def _bound(value: str | None, end: bool) -> str | None:
    """A date (whole day) or an ISO-8601 UTC timestamp, as a millisecond ISO string."""
    if value is None or value == "":
        return None
    if _DATE.match(value):
        stamp = value + ("T23:59:59.999Z" if end else "T00:00:00.000Z")
    elif _STAMP.match(value):
        stamp = value
    else:
        raise DomainError("BAD_SHAPE", "from and to are dates (YYYY-MM-DD) or UTC timestamps "
                          "(YYYY-MM-DDThh:mm:ssZ)", {"value": value[:40]})
    try:
        t = datetime.strptime(stamp.replace("Z", "+0000"),
                              "%Y-%m-%dT%H:%M:%S.%f%z" if "." in stamp else "%Y-%m-%dT%H:%M:%S%z")
    except ValueError as exc:
        raise DomainError("BAD_SHAPE", "not a real date", {"value": value[:40]}) from exc
    t = t.astimezone(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def _latest(rows: list[BatchStatsRow]) -> list[BatchStatsRow]:
    best: dict[str, BatchStatsRow] = {}
    for r in rows:
        if r.batch_id not in best or (r.imported_at, r.id) > (best[r.batch_id].imported_at, best[r.batch_id].id):
            best[r.batch_id] = r
    return sorted(best.values(), key=lambda r: (r.signed_at, r.batch_id))


def product_history(unit_id: str, product_id: str, date_from: str | None = None,
                    date_to: str | None = None) -> HistoryOut:
    lo, hi = _bound(date_from, end=False), _bound(date_to, end=True)
    if lo and hi and lo > hi:
        raise DomainError("BAD_SHAPE", "from is after to", {"from": date_from, "to": date_to})
    with SessionLocal() as s:
        stored = list(s.scalars(select(BatchStatsRow).where(BatchStatsRow.unit_id == unit_id,
                                                            BatchStatsRow.product_id == product_id)))
    rows = _latest(stored)
    chart = pchart([ChartRow(r.batch_id, r.signed_at, r.scanned, r.fail_count, r.seeded, r.model_version,
                             r.rule_set_version, r.imported_at) for r in rows])

    def inside(at: str) -> bool:
        return (lo is None or at >= lo) and (hi is None or at <= hi)

    shown = [r for r in rows if inside(r.signed_at)]
    shown_ids = {r.batch_id for r in shown}
    seeded = sum(1 for r in shown if r.seeded)
    mix: Counter[str] = Counter()
    for r in shown:
        mix.update(json.loads(r.defect_mix_json))
    return HistoryOut(
        defect_mix_total=dict(sorted((t, n) for t, n in mix.items() if n)),
        product_id=product_id, label=SEEDED_LABEL if seeded else None, seeded_rows=seeded,
        real_rows=len(shown) - seeded, baseline_n=BASELINE_N, sigmas=chart.sigmas, date_from=lo, date_to=hi,
        segments=chart.segments, points=[p for p in chart.points if p.batch_id in shown_ids],
        annotations=[a for a in chart.annotations if a.at_batch_id in shown_ids],
        rows=[HistoryRow(batch_id=r.batch_id, signed_at=r.signed_at, scanned=r.scanned, pass_=r.pass_count,
                         fail=r.fail_count, unsure_resolved=r.unsure_resolved, defect_rate=r.defect_rate,
                         defect_mix=json.loads(r.defect_mix_json), model_version=r.model_version,
                         rule_set_version=r.rule_set_version, seeded=r.seeded) for r in shown],
    )
