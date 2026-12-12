"""Scan and decision flow (P1 Tasks 7 and 8a). Owner: P1.

POST /scans
  1. batch belongs to the caller's unit and is open; capture_source must be "live_camera"
  2. every frame is hashed AS RECEIVED (before any decode or resize) and stored full-resolution
     at <DATA_DIR>/fullres/<unit>/<sha256>.<ext> (R-15)
  3. scored with the batch's PINNED model; regions measured at the batch's pinned PASS
     threshold; the band comes from the batch's pinned thresholds (never the current model's)
  4. the operator's own call (second-opinion mode) is saved with the scan, before the verdict
     is returned
  5. PASS  -> the record is appended at once (next "none")
     FAIL  -> pending, the operator picks the defect type (next "choose_defect_type")
     UNSURE-> pending, the operator decides pass/fail with a reason (next "decide_unsure")
     a frame the gate rejects is not scored or stored: verdict "rejected_frame" + instructions
  Idempotent on idem_key: a retry returns the stored answer.

POST /scans/{serial_id}/decision
  rules.pinned_rule_set + rules.apply on the stored severity; final verdict per C-011:
  reject -> fail, accept -> pass, flag -> the operator's decision stands (counted as flagged).
  trust.append_record with the decision's idem_key (C-007): retries return the same hash.
  The deciding operator is human_override.operator_id (their user_id).
"""

from __future__ import annotations

import hashlib
import json
import logging
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..core.errors import DomainError
from ..core.rbac import Principal, get_or_404
from ..db.models_core import Batch
from ..db.models_vision import ScoredScan
from ..db.session import SessionLocal, WriteSession
from ..schemas.common import fmt6, utc_now_ms
from ..schemas.detection import DetectionResult
from ..schemas.scan_record import HumanOverride, ScanRecordDraft
from ..schemas.scan_request import DecisionRequest, ScanRequest
from ..schemas.scan_response import DecisionResponse, RuleResultBrief, ScanResponse, ThresholdInfo
from . import approvals, rules, trust, vision
from .rules.engine import final_verdict

log = logging.getLogger("inspect_chain")

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_FRAMES = 3
# Operator warnings on a scored scan (ScanResponse.messages); the screen translates by prefix.
MSG_LOT_PREFIX = "Lot card shows"
MSG_DUP_PREFIX = "The same photo was already sent for item"
NEXT = {"pass": "none", "fail": "choose_defect_type", "unsure": "decide_unsure"}


def parse_request(fields: dict) -> ScanRequest:
    try:
        for key in ("client_checks", "camera"):
            if isinstance(fields.get(key), str):
                fields[key] = json.loads(fields[key])
        if fields.get("operator_guess") in ("", None):
            fields.pop("operator_guess", None)
        return ScanRequest.model_validate(fields)
    except json.JSONDecodeError as exc:
        raise DomainError("BAD_SHAPE", f"form field is not valid JSON: {exc.msg}") from exc
    except ValidationError as exc:
        raise DomainError("BAD_SHAPE", "invalid scan request", json.loads(exc.json(include_url=False))) from exc


def _ext(frame: bytes) -> str:
    if frame[:3] == b"\xff\xd8\xff":
        return "jpg"
    if frame[:4] == b"\x89PNG":
        return "png"
    return "bin"


def _store_fullres(unit_id: str, frames: list[bytes]) -> list[str]:
    shas = []
    folder = get_settings().DATA_DIR / "fullres" / unit_id
    folder.mkdir(parents=True, exist_ok=True)
    for f in frames:
        sha = hashlib.sha256(f).hexdigest()  # bytes as received, before any decode
        path = folder / f"{sha}.{_ext(f)}"
        if not path.exists():
            path.write_bytes(f)
        shas.append(sha)
    return shas


def band(score: str, t_pass: str, t_unsure: str) -> str:
    s = Decimal(score)
    if s <= Decimal(t_pass):
        return "pass"
    return "unsure" if s <= Decimal(t_unsure) else "fail"


def _threshold(b: Batch) -> ThresholdInfo:
    return ThresholdInfo(pass_=b.threshold_pass, unsure=b.threshold_unsure, status=b.threshold_status or "provisional")


def _existing(idem_key: str) -> ScoredScan | None:
    with SessionLocal() as s:
        return s.scalar(select(ScoredScan).where(ScoredScan.idem_key == idem_key))


def _replay(row: ScoredScan, who: Principal, batch_id: str) -> ScanResponse:
    if row.unit_id != who.unit_id or row.batch_id != batch_id:
        raise DomainError("DUPLICATE_REQUEST", "this idem_key was already used for another scan")
    return ScanResponse.model_validate_json(row.response_json)


def _draft(row: ScoredScan, b: Batch, det: DetectionResult, *, override: HumanOverride | None,
           defect_type: str | None, rule_id: str | None, rule_result: str | None, final: str) -> dict:
    d = ScanRecordDraft(
        serial_id=row.serial_id, batch_id=row.batch_id, operator_id=row.operator_id,
        image_sha256_full=row.image_sha256_full, image_sha256_inference_input=row.image_sha256_inference_input,
        detector_score=row.score, threshold_pass=b.threshold_pass, threshold_unsure=b.threshold_unsure,
        model_version=row.model_version, ai_verdict=row.ai_verdict, human_override=override,
        second_opinion=row.second_opinion, defect_type=defect_type,
        severity_pct=row.severity_pct,
        rule_id=rule_id, rule_result=rule_result, lighting_score=det.gate.lighting_score,
        glare_masked_pct=det.glare_masked_pct, gate_results=dict(det.gate.checks),
        lot_card_match=row.lot_card_match, camera_id=row.camera_id, final_verdict=final)
    return d.model_dump(mode="json")


def scan(who: Principal, req: ScanRequest, frames: list[bytes]) -> ScanResponse:
    if not who.user_id:
        raise DomainError("FORBIDDEN", "scans need an operator login")
    if not frames or len(frames) > MAX_FRAMES:
        raise DomainError("BAD_SHAPE", f"send 1 to {MAX_FRAMES} frames")
    if any(not f or len(f) > MAX_IMAGE_BYTES for f in frames):
        raise DomainError("BAD_SHAPE", "every frame must be a non-empty image up to 15 MB")

    if req.capture_source == "file_upload" and not get_settings().ALLOW_FILE_SCANS:
        raise DomainError("BAD_SHAPE", "photo uploads are switched off on this server (ALLOW_FILE_SCANS): "
                                       "scan with the live camera")
    with SessionLocal() as s:
        b = get_or_404(s, Batch, req.batch_id, who)
    if b.status != "open":
        raise DomainError("BATCH_LOCKED", f"batch {b.batch_id} is {b.status}: scanning is closed")
    if not (b.model_version and b.threshold_pass and b.threshold_unsure):
        raise DomainError("NO_MODEL", f"batch {b.batch_id} has no pinned model")
    prior = _existing(req.idem_key)
    if prior is not None:
        return _replay(prior, who, req.batch_id)

    shas = _store_fullres(who.unit_id, frames)
    det, rep, inference_sha = vision.score_for_scan(frames, b.model_version, b.threshold_pass)
    det = DetectionResult.model_validate(det)
    if not det.ok:
        return ScanResponse(serial_id=None, verdict="rejected_frame", score=None, threshold=None,
                            heatmap_url=None, messages=det.gate.messages or ["Capture again"], next="none")
    if det.model_version != b.model_version:
        raise DomainError("BAD_SCORE", "scored with a model other than the batch's pinned one",
                          {"pinned": b.model_version, "scored": det.model_version})

    verdict = band(det.score, b.threshold_pass, b.threshold_unsure)
    severity = fmt6(sum((Decimal(r.area_pct_of_roi) for r in det.regions), Decimal(0))) if verdict != "pass" else "0.000000"
    camera = f"{req.camera.label} {req.camera.width}x{req.camera.height}"
    if req.capture_source == "file_upload":  # marked in the signed record (C-068)
        camera = f"source=file {camera}"

    # Task 9 flags (recorded, never a block): the lot card on the photo, and a photo that was
    # already sent for another item of this batch (a repeated full-resolution hash). Telling two
    # identical-looking ITEMS apart from appearance is not reliable, so only repeated photos count.
    lot_code = vision.read_lot_card(frames[rep], json.loads(b.roi_json) if b.roi_json else None)
    lot_match = None if lot_code is None else lot_code == b.lot_id
    duplicate_of = _photo_seen_before(b.batch_id, shas)
    warnings = []
    if lot_match is False:
        warnings.append(f"{MSG_LOT_PREFIX} {lot_code}; this batch is {b.lot_id}: check the item belongs to this lot")
    if duplicate_of:
        warnings.append(f"{MSG_DUP_PREFIX} {duplicate_of}: capture this item again")
    try:
        with WriteSession.begin() as s:
            seq = (s.scalar(select(func.max(ScoredScan.seq)).where(ScoredScan.batch_id == b.batch_id)) or 0) + 1
            serial = f"{b.batch_id}-{seq:04d}"
            resp = ScanResponse(serial_id=serial, verdict=verdict, score=det.score, threshold=_threshold(b),
                                heatmap_url=f"/scans/{serial}/heatmap" if det.anomaly_map_path else None,
                                messages=warnings, next=NEXT[verdict])
            row = ScoredScan(serial_id=serial, unit_id=who.unit_id, batch_id=b.batch_id, seq=seq,
                             operator_id=who.user_id, idem_key=req.idem_key, status="pending",
                             ai_verdict=verdict, score=det.score, severity_pct=severity,
                             model_version=det.model_version, image_sha256_full=shas[rep],
                             image_sha256_inference_input=inference_sha or hashlib.sha256(frames[rep]).hexdigest(),
                             frames_json=json.dumps(shas), detection_json=det.model_dump_json(),
                             camera_id=camera[:200], second_opinion=req.operator_guess,
                             duplicate_of=duplicate_of, lot_card_code=lot_code,
                             lot_card_match=lot_match,
                             response_json=resp.model_dump_json(by_alias=True), created_at=utc_now_ms())
            s.add(row)
    except IntegrityError:  # the same idem_key raced in: answer like a retry
        prior = _existing(req.idem_key)
        if prior is None:
            raise
        return _replay(prior, who, req.batch_id)

    if verdict == "pass":
        record_hash = trust.append_record(b.batch_id, _draft(row, b, det, override=None, defect_type=None,
                                                             rule_id=None, rule_result=None, final="pass"),
                                          req.idem_key)
        _mark_recorded(serial, record_hash, req.idem_key)
    return resp


def _photo_seen_before(batch_id: str, shas: list[str]) -> str | None:
    """Serial of an earlier scan in the batch that was sent one of these exact photos."""
    wanted = set(shas)
    with SessionLocal() as s:
        for serial, frames_json in s.execute(select(ScoredScan.serial_id, ScoredScan.frames_json)
                                             .where(ScoredScan.batch_id == batch_id).order_by(ScoredScan.seq)):
            if wanted & set(json.loads(frames_json)):
                return serial
    return None


def _mark_recorded(serial: str, record_hash: str, idem_key: str) -> None:
    with WriteSession.begin() as s:
        r = s.get(ScoredScan, serial)
        r.status, r.record_hash, r.decision_idem_key, r.decided_at = "recorded", record_hash, idem_key, utc_now_ms()


def _get(who: Principal, serial_id: str) -> ScoredScan:
    with SessionLocal() as s:
        row = s.get(ScoredScan, serial_id)
    if row is None or row.unit_id != who.unit_id:
        raise DomainError("NOT_FOUND", f"scan {serial_id} not found")
    return row


def decide(who: Principal, serial_id: str, body: DecisionRequest) -> DecisionResponse:
    row = _get(who, serial_id)
    if row.ai_verdict == "pass":
        raise DomainError("BAD_TRANSITION", "PASS items are recorded when scanned: nothing to decide")
    with SessionLocal() as s:
        b = s.get(Batch, row.batch_id)
    det = DetectionResult.model_validate_json(row.detection_json)
    reason = (body.reason or "").strip()

    if row.ai_verdict == "unsure" and body.decision is None:
        raise DomainError("BAD_SHAPE", "an UNSURE item needs your decision: pass or fail")
    decision = body.decision or "fail"  # an AI FAIL stands unless the operator overrides it
    overriding = row.ai_verdict == "unsure" or decision != row.ai_verdict
    if overriding and not reason:
        raise DomainError("BAD_SHAPE", "give a short reason for the decision")
    if decision == "pass" and body.defect_type:
        raise DomainError("BAD_SHAPE", "a passed item has no defect type")
    if decision == "fail" and not body.defect_type:
        raise DomainError("BAD_SHAPE", "choose the defect type")

    override = HumanOverride(operator_id=who.user_id, decision=decision, reason=reason) if overriding else None
    rule_id = rule_action = None
    final = decision
    if decision == "fail":
        result = rules.apply(rules.pinned_rule_set(row.batch_id), body.defect_type, row.severity_pct, [])
        rule_id, rule_action = result.rule_id, result.action
        final = final_verdict(rule_action, decision)  # C-011, one definition for everyone

    draft = _draft(row, b, det, override=override, defect_type=body.defect_type, rule_id=rule_id,
                   rule_result=rule_action, final=final)
    record_hash = trust.append_record(row.batch_id, draft, body.idem_key)
    _mark_recorded(serial_id, record_hash, body.idem_key)
    try:  # Task 8b: an item judged good against the detector is proposed as a new sample
        approvals.propose_sample(serial_id, b.product_id, final, reason or None)
    except Exception:  # noqa: BLE001 - the record is already appended; a proposal is optional
        log.exception("could not propose scan %s as a sample", serial_id)
    return DecisionResponse(record_hash=record_hash,
                            rule_result=RuleResultBrief(rule_id=rule_id, action=rule_action) if rule_action else None)


def scan_state(who: Principal, serial_id: str) -> dict:
    row = _get(who, serial_id)
    return {**json.loads(row.response_json), "status": row.status, "record_hash": row.record_hash,
            "batch_id": row.batch_id, "second_opinion": row.second_opinion, "duplicate_of": row.duplicate_of,
            "lot_card_code": row.lot_card_code, "lot_card_match": row.lot_card_match}


def flags_for(who: Principal, batch_id: str) -> list[dict]:
    """Task 9 flags in a batch: a photo sent for two items, a lot card for another lot."""
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)
        rows = list(s.scalars(select(ScoredScan).where(ScoredScan.batch_id == batch_id).order_by(ScoredScan.seq)))
    out = []
    for r in rows:
        if r.duplicate_of:
            out.append({"serial_id": r.serial_id, "kind": "duplicate_photo", "other_serial_id": r.duplicate_of,
                        "detail": f"{r.serial_id} was sent the same photo as {r.duplicate_of}"})
        if r.lot_card_match is False:
            out.append({"serial_id": r.serial_id, "kind": "lot_card_mismatch", "lot_card_code": r.lot_card_code,
                        "detail": f"{r.serial_id}: lot card shows {r.lot_card_code}"})
    return out


def pending_for(who: Principal, batch_id: str) -> list[dict]:
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)
        rows = s.scalars(select(ScoredScan).where(ScoredScan.batch_id == batch_id, ScoredScan.status == "pending")
                         .order_by(ScoredScan.seq))
        return [{**json.loads(r.response_json), "status": r.status, "batch_id": r.batch_id,
                 "second_opinion": r.second_opinion} for r in rows]


def heatmap_path(who: Principal, serial_id: str):
    row = _get(who, serial_id)
    rel = DetectionResult.model_validate_json(row.detection_json).anomaly_map_path
    path = get_settings().DATA_DIR / rel if rel else None
    if path is None or not path.is_file():
        raise DomainError("NOT_FOUND", f"no heatmap for scan {serial_id}")
    return path
