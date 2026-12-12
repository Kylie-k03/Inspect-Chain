"""Owner approvals: nothing changes the model without the owner (P1 Task 8b). Owner: P1.

  propose_sample(scan, final)  called after a decision is recorded. When the operator judged an
                               item GOOD although the detector said UNSURE or FAIL, its photo is
                               proposed as a new good sample (the model learns what normal looks
                               like). One proposal per scan.
  approve add_sample           the full-resolution photo goes through the quality gate and becomes
                               a setup sample. When RETRAIN_AFTER new samples have built up since
                               the current model, a new_model approval is proposed.
  preview new_model            builds the candidate model (not current) and stores before/after
                               thresholds in the approval, so the owner sees what would change
  approve new_model            builds it if needed, then makes it current. Running batches keep
                               the model they pinned; new batches pin the new one.
  reject                       nothing changes; the decision and who made it are kept.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..core.errors import DomainError
from ..core.rbac import Principal
from ..core.switch import resolve
from ..db.models_vision import Approval, ScoredScan
from ..db.session import SessionLocal, WriteSession
from ..schemas.common import utc_now_ms
from . import vision
from .vision.frozen import block_model_change

RETRAIN_AFTER = 5


def approval_out(a: Approval) -> dict:
    payload = json.loads(a.payload_json)
    if a.kind == "add_sample":
        title = f"Add scan {payload['serial_id']} as a good sample"
        detail = (f"The detector said {payload['ai_verdict'].upper()} (score {payload['score']}); "
                  f"the operator judged it good: {payload.get('reason') or 'no reason given'}.")
    else:
        title = f"Use a new model for {a.product_id}"
        detail = f"{payload['new_samples']} new good samples were approved since the current model."
    return {"approval_id": a.approval_id, "kind": a.kind, "status": a.status, "product_id": a.product_id,
            "title": title, "detail": detail, "payload": payload, "created_at": a.created_at,
            "decided_by": a.decided_by, "decided_at": a.decided_at, "note": a.note}


def _add(unit_id: str, product_id: str, kind: str, payload: dict, source: str | None) -> bool:
    try:
        with WriteSession.begin() as s:
            s.add(Approval(approval_id=f"AP-{uuid.uuid4().hex[:12]}", unit_id=unit_id, product_id=product_id,
                           kind=kind, status="pending", source=source, payload_json=json.dumps(payload, sort_keys=True),
                           created_at=utc_now_ms()))
        return True
    except IntegrityError:  # already proposed for this source
        return False


def propose_sample(serial_id: str, product_id: str, final: str, reason: str | None) -> bool:
    """After a decision: propose the photo of an item judged good against the detector."""
    with SessionLocal() as s:
        row = s.get(ScoredScan, serial_id)
    if row is None or final != "pass" or row.ai_verdict == "pass":
        return False
    ext = {"jpg", "png"}
    folder = get_settings().DATA_DIR / "fullres" / row.unit_id
    path = next((f"fullres/{row.unit_id}/{row.image_sha256_full}.{e}" for e in sorted(ext)
                 if (folder / f"{row.image_sha256_full}.{e}").exists()), None)
    if path is None:
        return False
    payload = {"serial_id": serial_id, "batch_id": row.batch_id, "image_sha256": row.image_sha256_full,
               "path": path, "ai_verdict": row.ai_verdict, "score": row.score, "reason": reason,
               "model_version": row.model_version}
    return _add(row.unit_id, product_id, "add_sample", payload, source=f"scan:{serial_id}")


def _pending_new_model(product_id: str) -> Approval | None:
    with SessionLocal() as s:
        return s.scalar(select(Approval).where(Approval.product_id == product_id, Approval.kind == "new_model",
                                               Approval.status == "pending"))


def _maybe_propose_new_model(unit_id: str, product_id: str) -> None:
    n = resolve("vision", "samples_since_current")(product_id)
    if n < RETRAIN_AFTER or _pending_new_model(product_id) is not None:
        return
    try:
        before = vision.current_model(product_id)
    except DomainError:
        before = None
    _add(unit_id, product_id, "new_model", {"new_samples": n, "before": before, "after": None}, source=None)


def list_for(who: Principal, status: str | None = "pending") -> list[dict]:
    with SessionLocal() as s:
        stmt = select(Approval).where(Approval.unit_id == who.unit_id).order_by(Approval.created_at, Approval.approval_id)
        if status:
            stmt = stmt.where(Approval.status == status)
        return [approval_out(a) for a in s.scalars(stmt)]


def _get(who: Principal, approval_id: str) -> Approval:
    with SessionLocal() as s:
        a = s.get(Approval, approval_id)
    if a is None or a.unit_id != who.unit_id:
        raise DomainError("NOT_FOUND", f"approval {approval_id} not found")
    return a


def _pending(who: Principal, approval_id: str) -> Approval:
    a = _get(who, approval_id)
    if a.status != "pending":
        raise DomainError("BAD_TRANSITION", f"approval {approval_id} is already {a.status}")
    return a


def _save(a: Approval, *, status: str | None = None, payload: dict | None = None, who: Principal | None = None,
          note: str | None = None) -> dict:
    with WriteSession.begin() as s:
        row = s.get(Approval, a.approval_id)
        if status is not None:
            if row.status != "pending":
                raise DomainError("BAD_TRANSITION", f"approval {a.approval_id} is already {row.status}")
            row.status, row.decided_by, row.decided_at = status, who.user_id if who else None, utc_now_ms()
        if payload is not None:
            row.payload_json = json.dumps(payload, sort_keys=True)
        if note is not None:
            row.note = note
        s.flush()
        return approval_out(row)


def preview(who: Principal, approval_id: str) -> dict:
    a = _pending(who, approval_id)
    if a.kind != "new_model":
        raise DomainError("BAD_SHAPE", "only a new-model approval has a preview")
    block_model_change(a.product_id)  # C-069
    after = resolve("vision", "train")(a.product_id, make_current=False)
    payload = {**json.loads(a.payload_json), "after": after.model_dump(mode="json")}
    return _save(a, payload=payload)


def approve(who: Principal, approval_id: str, note: str | None = None) -> dict:
    a = _pending(who, approval_id)
    payload = json.loads(a.payload_json)
    if a.kind == "add_sample":
        data = (get_settings().DATA_DIR / payload["path"]).read_bytes()
        sample = resolve("vision", "add_sample")(a.unit_id, a.product_id, data, who.user_id)
        payload["sample_id"] = sample["sample_id"]
        out = _save(a, status="approved", payload=payload, who=who, note=note)
        _maybe_propose_new_model(a.unit_id, a.product_id)
        return out
    block_model_change(a.product_id)  # C-069: a new model would replace frozen thresholds
    if not payload.get("after"):
        payload["after"] = resolve("vision", "train")(a.product_id, make_current=False).model_dump(mode="json")
    resolve("vision", "activate_model")(a.product_id, payload["after"]["model_version"])
    return _save(a, status="approved", payload=payload, who=who, note=note)


def reject(who: Principal, approval_id: str, note: str | None = None) -> dict:
    return _save(_pending(who, approval_id), status="rejected", who=who, note=note)


def image_path(who: Principal, approval_id: str):
    a = _get(who, approval_id)
    rel = json.loads(a.payload_json).get("path")
    path = get_settings().DATA_DIR / rel if rel else None
    if path is None or not path.is_file():
        raise DomainError("NOT_FOUND", f"no photo for approval {approval_id}")
    return path
