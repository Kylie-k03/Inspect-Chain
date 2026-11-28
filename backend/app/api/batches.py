"""Batch routes. Owner: P2. P2 Task 5 (dispatch in Task 7, sign-off in Task 8).

POST /batches                         owner   open a batch (pins rules, model, thresholds, ROI)
GET  /batches                         any     list (buyers see only their batch)
GET  /batches/{batch_id}              any     one batch
GET  /batches/{batch_id}/pending      staff   scans waiting for an operator decision
POST /batches/{batch_id}/complete     owner   open -> complete (refused while scans are pending)
POST /batches/{batch_id}/reopen       owner   complete -> open
"""

from __future__ import annotations

from fastapi import APIRouter

from ..core.rbac import get_or_404, scoped
from ..db.models_core import Batch
from ..deps import AnyP, DbSession, OwnerP, StaffP
from ..schemas.batch import BatchCreate, BatchOut, PendingScansOut
from ..services import batches as svc
from ..services import vision

router = APIRouter(prefix="/batches", tags=["batches"])


@router.post("", response_model=BatchOut, status_code=201)
def create_batch(body: BatchCreate, who: OwnerP) -> BatchOut:
    return svc.create_batch(who, body)


@router.get("", response_model=list[BatchOut])
def list_batches(db: DbSession, who: AnyP, status: str | None = None) -> list[BatchOut]:
    stmt = scoped(Batch, who).order_by(Batch.created_at.desc(), Batch.batch_id)
    if status is not None:
        stmt = stmt.where(Batch.status == status)
    return [svc.batch_out(b) for b in db.scalars(stmt)]


@router.get("/{batch_id}", response_model=BatchOut)
def read_batch(batch_id: str, db: DbSession, who: AnyP) -> BatchOut:
    return svc.batch_out(get_or_404(db, Batch, batch_id, who))


@router.get("/{batch_id}/pending", response_model=PendingScansOut)
def pending(batch_id: str, db: DbSession, who: StaffP) -> PendingScansOut:
    b = get_or_404(db, Batch, batch_id, who)
    return PendingScansOut(batch_id=b.batch_id, pending=list(vision.pending_scans(b.batch_id)))


@router.post("/{batch_id}/complete", response_model=BatchOut)
def complete(batch_id: str, who: OwnerP) -> BatchOut:
    return svc.complete_batch(who, batch_id)


@router.post("/{batch_id}/reopen", response_model=BatchOut)
def reopen(batch_id: str, who: OwnerP) -> BatchOut:
    return svc.reopen_batch(who, batch_id)
