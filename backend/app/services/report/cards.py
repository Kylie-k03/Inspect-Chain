"""Defect cards: one per final-FAIL item. Owner: P3 (Task 2).

defect_cards(batch, records) -> list[Card]        fixed order: by serial_id
image_for(unit_id, sha256) -> bytes | None        a stored full-resolution photo, hash-checked

What a card shows comes from two places:
  * the SIGNED records: serial, operator id, AI and final verdict, override, defect type,
    severity, score against the pinned PASS threshold, rule result. These are the facts.
  * P1's working data on this server (scored_scans.detection_json, DATA_DIR/fullres and
    DATA_DIR/heatmaps): the photo, the heatmap and the region boxes. Pictures only.
A stored photo is shown only if its sha256 equals the record's image_sha256_full; otherwise
the card shows a placeholder and a flag. A missing file never stops the report.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...config import get_settings
from ...db.models_core import Batch
from ...db.session import SessionLocal
from ...schemas.detection import DetectionResult
from . import overlays
from .manifest_builder import is_override

MAX_CARDS = 40  # cards beyond this are listed in the table only, so the PDF stays a few MB

FLAG_TEXT = {
    "NO_SCAN_DATA": "No stored scan data on this server (for example seeded data): no photo or heatmap.",
    "IMAGE_MISSING": "The photo file is not stored on this server.",
    "IMAGE_HASH_MISMATCH": "The stored photo does not match the hash in the signed record, so it is not shown.",
    "IMAGE_UNREADABLE": "The stored photo could not be decoded.",
    "HEATMAP_MISSING": "No heatmap is stored for this scan.",
    "NO_REGIONS": "No defect region was located: the operator's decision is the only evidence.",
    "ALIGNED": "The item was aligned to a template before scoring: box positions on the photo are approximate.",
}


@dataclass
class Card:
    serial_id: str
    operator_id: str
    ai_verdict: str
    final_verdict: str
    defect_type: str
    severity_pct: str
    score: str
    threshold_pass: str
    margin: str  # score minus the PASS threshold, six decimals
    rule: str | None
    override: str | None  # plain sentence, or None
    second_opinion: str | None
    photo: str | None = None  # data: URI
    closeup: str | None = None  # data: URI
    flags: list[str] = field(default_factory=list)

    @property
    def margin_text(self) -> str:
        d = Decimal(self.margin)
        if d == 0:
            return "at the threshold"
        return f"{_six(abs(d))} {'above' if d > 0 else 'below'} the threshold"

    @property
    def flag_text(self) -> list[str]:
        return [FLAG_TEXT[f] for f in self.flags]


def _six(d: Decimal) -> str:
    return f"{d.quantize(Decimal('0.000001')):f}"


def image_for(unit_id: str, sha256: str) -> bytes | None:
    """The full-resolution photo stored as DATA_DIR/fullres/<unit>/<sha256>.<ext>, only if its
    bytes still hash to sha256. None when missing or different."""
    if len(sha256) != 64 or not all(c in "0123456789abcdef" for c in sha256):
        return None
    folder = get_settings().DATA_DIR / "fullres" / unit_id
    for path in sorted(folder.glob(f"{sha256}.*")):
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == sha256:
            return data
    return None


def _detections(batch_id: str) -> dict[str, DetectionResult]:
    """serial_id -> P1's stored DetectionResult. Empty when P1's tables do not exist (stub mode)."""
    try:
        from ...db.models_vision import ScoredScan
    except ImportError:  # pragma: no cover - P1 code always ships with the app
        return {}
    out: dict[str, DetectionResult] = {}
    with SessionLocal() as s:
        try:
            rows = s.execute(select(ScoredScan.serial_id, ScoredScan.detection_json)
                             .where(ScoredScan.batch_id == batch_id)).all()
        except Exception:  # noqa: BLE001 - table missing in a stripped test database
            return {}
    for serial, det_json in rows:
        try:
            out[serial] = DetectionResult.model_validate_json(det_json)
        except ValueError:
            continue
    return out


def _override_text(r: dict[str, Any]) -> str | None:
    o = r.get("human_override")
    if not o:
        return None
    if is_override(r):
        return f"{o['operator_id']} changed the AI call {r['ai_verdict'].upper()} to {o['decision'].upper()}: {o['reason']}"
    return f"{o['operator_id']} decided this UNSURE item as {o['decision'].upper()}: {o['reason']}"


def _card(r: dict[str, Any]) -> Card:
    score, t_pass = Decimal(r["detector_score"]), Decimal(r["threshold_pass"])
    rule = f"{r['rule_id']} ({r['rule_result']})" if r.get("rule_id") else None
    return Card(
        serial_id=r["serial_id"], operator_id=r["operator_id"], ai_verdict=r["ai_verdict"],
        final_verdict=r["final_verdict"], defect_type=r["defect_type"] or "not recorded",
        severity_pct=r["severity_pct"], score=r["detector_score"], threshold_pass=r["threshold_pass"],
        margin=_six(score - t_pass), rule=rule, override=_override_text(r),
        second_opinion=r.get("second_opinion"))


def _pictures(card: Card, unit_id: str, sha: str, det: DetectionResult | None,
              roi: dict[str, Any] | None) -> None:
    if det is None:
        card.flags.append("NO_SCAN_DATA")
        return
    photo = image_for(unit_id, sha)
    if photo is None:
        folder = get_settings().DATA_DIR / "fullres" / unit_id
        card.flags.append("IMAGE_HASH_MISMATCH" if any(folder.glob(f"{sha}.*")) else "IMAGE_MISSING")
    heat_path = get_settings().DATA_DIR / det.anomaly_map_path if det.anomaly_map_path else None
    heat = heat_path.read_bytes() if heat_path and heat_path.is_file() else None
    if heat is None:
        card.flags.append("HEATMAP_MISSING")
    regions = [reg.box for reg in det.regions]
    if not regions:
        card.flags.append("NO_REGIONS")
    if det.gate.aligned:
        card.flags.append("ALIGNED")
    if photo is None:
        return
    try:
        size = overlays.image_size(heat) if heat else None
        card.photo = overlays.data_uri(overlays.photo_with_boxes(photo, roi, regions, size))
        if heat:
            card.closeup = overlays.data_uri(overlays.heatmap_closeup(photo, roi, heat, regions))
    except Exception:  # noqa: BLE001 - a broken file gives a placeholder, never a failed report
        card.photo = card.closeup = None
        card.flags.append("IMAGE_UNREADABLE")


def defect_cards(batch: Batch, records: list[dict[str, Any]]) -> tuple[list[Card], int]:
    """Cards for the final-FAIL items (at most MAX_CARDS, by serial), and how many FAIL items
    there are in total."""
    fails = sorted((r for r in records if r["final_verdict"] == "fail"), key=lambda r: r["serial_id"])
    dets = _detections(batch.batch_id) if fails else {}
    roi = json.loads(batch.roi_json) if batch.roi_json else None
    cards = []
    for r in fails[:MAX_CARDS]:
        card = _card(r)
        _pictures(card, batch.unit_id, r["image_sha256_full"], dets.get(r["serial_id"]), roi)
        cards.append(card)
    return cards, len(fails)
