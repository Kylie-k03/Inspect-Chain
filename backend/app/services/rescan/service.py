"""Buyer re-scan: score the received items, compare, store. Owner: P3. P3 Task 8.

run_rescan(who, batch_id, req, frames) -> RescanResult     score with the bundle's model, compare, store
list_rescans(who, batch_id) -> list[RescanOut]             owner: all; buyer: the ones their link made

The comparison inputs come from what was signed:
  * model_version and shipped_scores.p95: the signed report manifest (signatures.manifest_json),
    byte-identical to the bundle's report_manifest; p95 is from final-PASS scores only
  * the PASS/UNSURE/FAIL bands: the batch's pinned thresholds, through P1's scans.band()
  * p0 and alpha: the values signed in the manifest's "rescan" block (R-31), so a later
    settings change cannot change the outcome; batches signed before that use RESCAN_P0 /
    RESCAN_ALPHA. The bundle's rescan_config carries the same two values.
Scoring is P1's vision.rescan_score() on the supplier's own server: frames go nowhere else, and
this module stores no image (P1's scorer may write its heatmap file under DATA_DIR).

Conditions: an item that fails P1's capture gate makes the result inconclusive
(conditions_differ). Lighting outside the recorded final-PASS range and a camera other than the
recorded ones are warnings only. The signed batch is never edited: only a rescans row is written.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from ...config import get_settings
from ...core.errors import DomainError
from ...core.rbac import Principal, Role
from ...db.models_buyer import Rescan
from ...db.models_core import Batch, SignatureRow
from ...db.session import SessionLocal, WriteSession
from ...schemas.common import utc_now_ms
from ...schemas.report_manifest import rescan_parameters
from ...schemas.rescan_result import RescanResult
from ...schemas.scan_request import CameraInfo
from .. import vision
from ..scans import MAX_IMAGE_BYTES, band
from ..trust.append import records_for_batch
from .outcome import Conditions, RescanConfig, compare

MAX_ITEMS = 10
MAX_FRAMES_PER_ITEM = 3
MAX_REQUEST_BYTES = 64 * 1024 * 1024  # all frames of one re-scan together (30 frames x ~2 MB phone JPEGs)
RESCAN_STATUSES = ("signed", "amended")
MODEL_UNAVAILABLE = "unavailable on this server"


class RescanItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    frames: int = Field(ge=0, le=MAX_FRAMES_PER_ITEM)
    excluded: bool = False  # damaged in transit: not scored, not counted

    @model_validator(mode="after")
    def _frames(self) -> "RescanItem":
        if self.excluded and self.frames:
            raise ValueError("an item marked damaged is not scanned: send no frames for it")
        if not self.excluded and not self.frames:
            raise ValueError("send 1 to 3 frames for each item that is not marked damaged")
        return self


class RescanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[RescanItem] = Field(min_length=1, max_length=MAX_ITEMS)
    camera: CameraInfo


class RescanOut(BaseModel):
    id: int
    created_at: str
    result: RescanResult


def parse_request(items_json: str, camera_json: str) -> RescanRequest:
    try:
        return RescanRequest(items=json.loads(items_json), camera=json.loads(camera_json))
    except (ValueError, TypeError) as exc:
        raise DomainError("BAD_SHAPE", "the re-scan request is not valid", {"error": str(exc)[:300]}) from exc


def _split(req: RescanRequest, frames: list[bytes]) -> list[list[bytes]]:
    if sum(i.frames for i in req.items) != len(frames):
        raise DomainError("BAD_SHAPE", "the number of frames does not match the items",
                          {"frames": len(frames), "expected": sum(i.frames for i in req.items)})
    if any(len(f) > MAX_IMAGE_BYTES for f in frames):
        raise DomainError("BAD_SHAPE", f"a frame is larger than {MAX_IMAGE_BYTES} bytes")
    if sum(len(f) for f in frames) > MAX_REQUEST_BYTES:
        raise DomainError("BAD_SHAPE", f"the frames together are larger than {MAX_REQUEST_BYTES} bytes")
    out, at = [], 0
    for item in req.items:
        out.append(frames[at:at + item.frames])
        at += item.frames
    return out


def _signed_inputs(batch_id: str) -> tuple[Batch, dict[str, Any], list[dict[str, Any]]]:
    with SessionLocal() as s:
        batch = s.get(Batch, batch_id)
        if batch is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} not found")
        if batch.status not in RESCAN_STATUSES:
            raise DomainError("BAD_TRANSITION", f"batch {batch_id} is {batch.status}: a re-scan "
                              "compares with a signed batch", {"status": batch.status})
        sig = s.get(SignatureRow, batch_id)
        if sig is None:
            raise DomainError("VERIFY_FAILED", f"batch {batch_id} has no stored signature")
        records = records_for_batch(batch_id, s)
        s.expunge(batch)
        return batch, json.loads(sig.manifest_json), records


def _warnings(lighting: list[str], camera: str, records: list[dict[str, Any]]) -> list[str]:
    out = []
    shipped = [Decimal(r["lighting_score"]) for r in records if r["final_verdict"] == "pass"]
    if shipped and lighting:
        lo, hi = min(shipped), max(shipped)
        outside = sum(1 for x in lighting if not lo <= Decimal(x) <= hi)
        if outside:
            out.append(f"Lighting on {outside} of {len(lighting)} item(s) is outside the recorded "
                       f"range ({lo} to {hi}).")
    recorded = sorted({r["camera_id"] for r in records})
    if recorded and camera not in recorded:
        out.append(f"Buyer camera ({camera}) differs from the recorded camera(s): {', '.join(recorded)}.")
    return out


def run_rescan(who: Principal, batch_id: str, req: RescanRequest, frames: list[bytes]) -> RescanResult:
    """The caller (api/rescan.py) has checked that this buyer's link names this batch."""
    per_item = _split(req, frames)
    batch, manifest, records = _signed_inputs(batch_id)
    p0, alpha = rescan_parameters(manifest, get_settings())  # fixed at signing (R-31)
    bundle_model = manifest["model_version"]
    cfg = RescanConfig(batch_id=batch_id, bundle_model_version=bundle_model,
                       shipped_p95=(manifest.get("shipped_scores") or {}).get("p95"),
                       p0=p0, alpha=alpha)

    scores: list[str] = []
    verdicts: list[str] = []
    lighting: list[str] = []
    gate_ok, used_model = True, bundle_model
    for item, item_frames in zip(req.items, per_item):
        if item.excluded:
            continue
        try:
            det = vision.rescan_score(item_frames, bundle_model)
        except DomainError as exc:
            if exc.code.value != "NO_MODEL":
                raise
            used_model = MODEL_UNAVAILABLE
            break
        if det.model_version != bundle_model:
            used_model = det.model_version
        lighting.append(det.gate.lighting_score)
        if not det.ok or det.score is None:
            gate_ok = False
            scores.append("0.000000")  # counted, never scored: the result is inconclusive
            verdicts.append("rejected_frame")
            continue
        scores.append(det.score)
        verdicts.append(band(det.score, batch.threshold_pass or det.threshold_pass,
                             batch.threshold_unsure or det.threshold_unsure))
    counted = sum(1 for i in req.items if not i.excluded)
    if used_model == MODEL_UNAVAILABLE:  # nothing could be scored with the bundle's model
        scores, verdicts = ["0.000000"] * counted, ["rejected_frame"] * counted

    camera = f"{req.camera.label} {req.camera.width}x{req.camera.height}"
    cond = Conditions(model_version=used_model, gate_ok=gate_ok,
                      items_excluded=len(req.items) - counted,
                      warnings=_warnings(lighting, camera, records))
    result = compare(scores, verdicts, cfg, cond)
    with WriteSession.begin() as s:
        s.add(Rescan(unit_id=batch.unit_id, batch_id=batch_id, outcome=result.outcome,
                     reason=result.reason, result_json=result.model_dump_json(),
                     created_by=who.actor_id, created_at=utc_now_ms()))
    return result


def list_rescans(who: Principal, batch_id: str) -> list[RescanOut]:
    """Owner: every re-scan of the batch. Buyer: only the ones made with their own link."""
    with SessionLocal() as s:
        q = select(Rescan).where(Rescan.batch_id == batch_id, Rescan.unit_id == who.unit_id)
        if who.role == Role.BUYER:
            q = q.where(Rescan.created_by == who.actor_id)
        rows = s.scalars(q.order_by(Rescan.id)).all()
        return [RescanOut(id=r.id, created_at=r.created_at,
                          result=RescanResult.model_validate_json(r.result_json)) for r in rows]
