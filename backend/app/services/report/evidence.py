"""Report evidence beyond page 1. Owner: P3 (Task 3).

evidence(batch, manifest, records) -> Evidence       coverage, scores, UNSURE items, capture checks
gallery(batch, records, seed) -> Gallery              closest passing calls + a seeded random sample
mid_shift_alerts(batch, records) -> list[str]         the alert rules replayed (not signed)
gallery_seed(manifest_sha256) -> int                  the default seed, stored in the reports row

A clean batch gets the same evidence as a defective one, so "no defects detected within scope"
always comes with what was looked at and how close the passed items came to the threshold.
Numbers come from the SIGNED manifest where it has them (coverage, counts) and otherwise from
the signed records, through the same helpers the manifest uses. Calibration figures come from
P1's stored thresholds for the batch's pinned model; when they are not on this server the report
says so instead of guessing. Re-rendering a batch gives the same content: the random gallery
uses a stored seed, and nothing reads the clock.
"""

from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...db.models_core import Batch
from ...db.session import SessionLocal
from ...schemas.dispatch import AqlOut
from ...schemas.rule_set import BuyerLimits
from ..rules.aql import aql_result
from . import overlays
from .cards import image_for
from .manifest_builder import is_override

CLOSEST_N = 5
RANDOM_N = 6


@dataclass
class ScoreStats:
    count: int
    highest: str | None
    highest_serial: str | None
    margin: str | None  # threshold_pass minus the highest score (positive = below the threshold)
    median: str | None


@dataclass
class Calibration:
    available: bool
    heldout_median: str | None = None
    heldout_max: str | None = None
    n_samples: int | None = None
    status: str | None = None


@dataclass
class Evidence:
    coverage_line: str
    ai_pass: ScoreStats  # items the AI passed and that shipped as PASS
    person_passed: list[dict[str, str]]  # AI FAIL / UNSURE items a person passed
    unsure: list[dict[str, str]]
    checks: list[dict[str, Any]]  # capture check -> failures
    lighting: tuple[str, str] | None
    calibration: Calibration
    histogram: str | None  # SVG
    aql: AqlOut


@dataclass
class GalleryItem:
    serial_id: str
    score: str
    operator_id: str
    image: str | None  # data: URI, or None (placeholder)


@dataclass
class Gallery:
    closest: list[GalleryItem]
    sample: list[GalleryItem]
    seed: int
    population: int
    images_available: int = field(default=0)


def _six(d: Decimal) -> str:
    return f"{d.quantize(Decimal('0.000001')):f}"


def gallery_seed(manifest_sha256: str) -> int:
    """Default seed for the random gallery: the first 8 hex of the signed manifest's hash.
    Anyone holding the bundle can recompute which items were drawn."""
    return int(manifest_sha256[:8], 16)


def _median(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    v = sorted(values)
    mid = len(v) // 2
    return v[mid] if len(v) % 2 else (v[mid - 1] + v[mid]) / 2


def _calibration(model_version: str | None) -> Calibration:
    if not model_version:
        return Calibration(False)
    try:
        from ...db.models_vision import VisionModel
        with SessionLocal() as s:
            row = s.scalar(select(VisionModel).where(VisionModel.model_version == model_version))
    except Exception:  # noqa: BLE001 - P1's tables are absent in a stripped database
        return Calibration(False)
    if row is None or not row.thresholds_json:
        return Calibration(False)
    t = json.loads(row.thresholds_json)
    return Calibration(True, t.get("heldout_median"), t.get("heldout_max"), t.get("n_samples"), t.get("status"))


def _histogram_svg(scores: list[Decimal], t_pass: Decimal, t_unsure: Decimal,
                   calib: Calibration) -> str | None:
    """Final-PASS scores in 20 bins, with the PASS / UNSURE thresholds and the calibration
    median and maximum (held-out good samples) as vertical lines."""
    if not scores:
        return None
    from .charts import GRID, INK, MUTED, SCAN

    hi = max(max(scores), t_unsure) * Decimal("1.1")
    bins = 20
    counts = Counter(min(bins - 1, int(s / hi * bins)) for s in scores)
    top = max(counts.values())
    left, plot_w, plot_h, top_pad = 36, 480, 120, 10
    width, height = left + plot_w + 12, top_pad + plot_h + 46
    base = top_pad + plot_h
    col = plot_w // bins

    def x_of(v: Decimal) -> int:
        return left + int(v / hi * plot_w)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" role="img" aria-label="Scores of passed items against the thresholds">',
             f'<line x1="{left}" y1="{base}" x2="{left + plot_w}" y2="{base}" stroke="{GRID}"/>',
             f'<text x="{left - 6}" y="{top_pad + 10}" font-size="11" fill="{MUTED}" text-anchor="end">{top}</text>',
             f'<text x="{left - 6}" y="{base}" font-size="11" fill="{MUTED}" text-anchor="end">0</text>']
    for b in range(bins):
        n = counts.get(b, 0)
        if n:
            h = max(2, plot_h * n // top)
            parts.append(f'<rect x="{left + b * col + 1}" y="{base - h}" width="{col - 2}" height="{h}" fill="{SCAN}"/>')
    lines = [(t_pass, "PASS limit", "#9a3412", "4 0"), (t_unsure, "UNSURE limit", "#9a6700", "4 0")]
    if calib.available and calib.heldout_median:
        lines.append((Decimal(calib.heldout_median), "calibration median", INK, "3 3"))
    if calib.available and calib.heldout_max:
        lines.append((Decimal(calib.heldout_max), "calibration max", INK, "1 3"))
    for i, (v, label, colour, dash) in enumerate(lines):
        x = x_of(v)
        parts.append(f'<line x1="{x}" y1="{top_pad}" x2="{x}" y2="{base}" stroke="{colour}" '
                     f'stroke-width="2" stroke-dasharray="{dash}"/>')
        parts.append(f'<text x="{min(x + 3, width - 120)}" y="{base + 16 + 12 * (i % 2)}" font-size="10" '
                     f'fill="{colour}">{label} {_six(v)}</text>')
    parts.append(f'<text x="{left}" y="{height - 4}" font-size="11" fill="{MUTED}">detector score '
                 f'(0 to {_six(hi)}); bars = items shipped as PASS</text></svg>')
    return "".join(parts)


def evidence(batch: Batch, manifest: dict[str, Any], records: list[dict[str, Any]]) -> Evidence:
    t_pass, t_unsure = Decimal(manifest["threshold_pass"]), Decimal(manifest["threshold_unsure"])
    shipped = [r for r in records if r["final_verdict"] == "pass"]
    ai_pass = sorted((r for r in shipped if r["ai_verdict"] == "pass"),
                     key=lambda r: (-Decimal(r["detector_score"]), r["serial_id"]))
    scores = [Decimal(r["detector_score"]) for r in ai_pass]
    top = ai_pass[0] if ai_pass else None
    stats = ScoreStats(
        count=len(ai_pass),
        highest=top["detector_score"] if top else None,
        highest_serial=top["serial_id"] if top else None,
        margin=_six(t_pass - Decimal(top["detector_score"])) if top else None,
        median=_six(_median(scores)) if scores else None)
    person_passed = [{"serial_id": r["serial_id"], "ai": r["ai_verdict"].upper(), "score": r["detector_score"],
                      "operator_id": r["human_override"]["operator_id"] if r["human_override"] else r["operator_id"],
                      "reason": (r["human_override"] or {}).get("reason", "")}
                     for r in sorted(shipped, key=lambda r: r["serial_id"])
                     if r["ai_verdict"] != "pass"]
    unsure = [{"serial_id": r["serial_id"], "score": r["detector_score"], "final": r["final_verdict"].upper(),
               "operator_id": (r["human_override"] or {}).get("operator_id", r["operator_id"]),
               "reason": (r["human_override"] or {}).get("reason", "")}
              for r in sorted(records, key=lambda r: r["serial_id"]) if r["ai_verdict"] == "unsure"]
    check_fail: Counter[str] = Counter()
    for r in records:
        for name, result in r["gate_results"].items():
            check_fail[name] += result == "fail"
    checks = [{"name": n, "failed": check_fail[n], "of": len(records)} for n in sorted(check_fail)]
    light = sorted(Decimal(r["lighting_score"]) for r in records)
    calib = _calibration(manifest.get("model_version"))
    return Evidence(
        coverage_line=f"{manifest['scanned']} of {manifest['batch_size']} items inspected",
        ai_pass=stats, person_passed=person_passed, unsure=unsure, checks=checks,
        lighting=(_six(light[0]), _six(light[-1])) if light else None,
        calibration=calib,
        histogram=_histogram_svg([Decimal(r["detector_score"]) for r in shipped], t_pass, t_unsure, calib),
        aql=aql_result(batch.size, records))


def _item(r: dict[str, Any], unit_id: str, roi: dict[str, Any] | None) -> GalleryItem:
    photo = image_for(unit_id, r["image_sha256_full"])
    image = None
    if photo is not None:
        try:
            image = overlays.data_uri(overlays.thumbnail(photo, roi))
        except Exception:  # noqa: BLE001 - unreadable file: placeholder
            image = None
    return GalleryItem(r["serial_id"], r["detector_score"], r["operator_id"], image)


def gallery(batch: Batch, records: list[dict[str, Any]], seed: int) -> Gallery:
    """Closest passing calls: the CLOSEST_N items the AI passed with the highest scores (nearest
    the threshold). Random sample: RANDOM_N other shipped items drawn with `seed`."""
    roi = json.loads(batch.roi_json) if batch.roi_json else None
    ai_pass = sorted((r for r in records if r["final_verdict"] == "pass" and r["ai_verdict"] == "pass"),
                     key=lambda r: (-Decimal(r["detector_score"]), r["serial_id"]))
    closest = ai_pass[:CLOSEST_N]
    taken = {r["serial_id"] for r in closest}
    rest = sorted((r for r in records if r["final_verdict"] == "pass" and r["serial_id"] not in taken),
                  key=lambda r: r["serial_id"])
    drawn = sorted(random.Random(seed).sample(rest, min(RANDOM_N, len(rest))), key=lambda r: r["serial_id"])
    g = Gallery([_item(r, batch.unit_id, roi) for r in closest], [_item(r, batch.unit_id, roi) for r in drawn],
                seed, len(rest))
    g.images_available = sum(i.image is not None for i in g.closest + g.sample)
    return g


def mid_shift_alerts(batch: Batch, records: list[dict[str, Any]]) -> list[str]:
    """The alert rules replayed over the signed records (workers/alert_worker.py). Not part of
    the signed manifest; the same sentences the dashboard showed during the shift."""
    from ...workers.alert_worker import config, detail, replay

    limit = BuyerLimits.model_validate_json(batch.buyer_limits_json).max_defect_rate \
        if batch.buyer_limits_json else None
    return [detail(a.alert_type, a.operator_id, a.value, a.window_start_seq, a.window_end_seq)
            for a in replay(records, config(limit))]


def override_count(records: list[dict[str, Any]]) -> int:
    return sum(1 for r in records if is_override(r))
