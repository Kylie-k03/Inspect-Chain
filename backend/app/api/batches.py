"""Batch routes. Owner: P2. P2 Task 5 (dispatch in Task 7, sign-off in Task 8).

POST /batches                         owner   open a batch (pins rules, model, thresholds, ROI)
GET  /batches                         any     list (buyers see only their batch)
GET  /batches/{batch_id}              any     one batch
GET  /batches/{batch_id}/dashboard    staff   live figures, operators, dispatch, allowed actions
GET  /batches/{batch_id}/pending      staff   scans waiting for an operator decision
GET  /batches/{batch_id}/dispatch     staff   Ready / Hold / Re-inspect with reasons, AQL block
GET  /batches/{batch_id}/bundle       any     signed bundle.json for the verifier (signed batches)
GET  /batches/{batch_id}/bundle.zip   any     the same, zipped with the separate files
POST /batches/{batch_id}/complete     owner   open -> complete (refused while scans are pending)
POST /batches/{batch_id}/reopen       owner   complete -> open
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Response

from ..core.rbac import get_or_404, scoped
from ..db.models_core import Batch
from ..deps import AnyP, DbSession, OwnerP, StaffP
from ..schemas.batch import BatchCreate, BatchOut, PendingScansOut
from ..schemas.dashboard import DashboardOut
from ..schemas.dispatch import DispatchOut
from ..services import batches as svc
from ..services import dashboard as dashboard_svc
from ..services import vision
from ..services.rules import dispatch as dispatch_svc
from ..services.trust import bundle as bundle_svc

router = APIRouter(prefix="/batches", tags=["batches"])


@router.post("", response_model=BatchOut, status_code=201)
def create_batch(body: BatchCreate, who: OwnerP) -> BatchOut:
    return svc.create_batch(who, body)


@router.get("", response_model=list[BatchOut])
def list_batches(db: DbSession, who: AnyP, status: str | None = None) -> list[BatchOut]:
    stmt = scoped(Batch, who).order_by(Batch.created_at.desc(), Batch.batch_id)
    if status is not None:
        stmt = stmt.where(Batch.status == status)
    return [svc.batch_out(b, who) for b in db.scalars(stmt)]


@router.get("/{batch_id}", response_model=BatchOut)
def read_batch(batch_id: str, db: DbSession, who: AnyP) -> BatchOut:
    return svc.batch_out(get_or_404(db, Batch, batch_id, who), who)


@router.get("/{batch_id}/dashboard", response_model=DashboardOut)
def dashboard(batch_id: str, who: StaffP) -> DashboardOut:
    return dashboard_svc.for_batch(who, batch_id)


@router.get("/{batch_id}/pending", response_model=PendingScansOut)
def pending(batch_id: str, db: DbSession, who: StaffP) -> PendingScansOut:
    b = get_or_404(db, Batch, batch_id, who)
    return PendingScansOut(batch_id=b.batch_id, pending=list(vision.pending_scans(b.batch_id)))


@router.get("/{batch_id}/dispatch", response_model=DispatchOut)
def dispatch(batch_id: str, who: StaffP) -> DispatchOut:
    return dispatch_svc.for_batch(who, batch_id)


@router.get("/{batch_id}/bundle")
def download_bundle(batch_id: str, db: DbSession, who: AnyP) -> Response:
    """bundle.json for the static verifier (owner, staff, or the buyer of this batch)."""
    get_or_404(db, Batch, batch_id, who)
    body = json.dumps(bundle_svc.build_bundle(batch_id), indent=2, ensure_ascii=False, sort_keys=True)
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{batch_id}-bundle.json"'})


@router.get("/{batch_id}/bundle.zip")
def download_bundle_zip(batch_id: str, db: DbSession, who: AnyP) -> Response:
    get_or_404(db, Batch, batch_id, who)
    data = bundle_svc._zip_bytes(bundle_svc.build_bundle(batch_id))
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{batch_id}-bundle.zip"'})


@router.post("/{batch_id}/complete", response_model=BatchOut)
def complete(batch_id: str, who: OwnerP) -> BatchOut:
    return svc.complete_batch(who, batch_id)


@router.post("/{batch_id}/reopen", response_model=BatchOut)
def reopen(batch_id: str, who: OwnerP) -> BatchOut:
    return svc.reopen_batch(who, batch_id)
