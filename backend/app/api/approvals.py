"""Owner approval queue (P1 Task 8b). Owner: P1. Rules: services/approvals.py.

GET  /approvals                          owner  pending items (?status=approved|rejected|all)
GET  /approvals/{approval_id}/image      owner  the proposed sample's photo
POST /approvals/{approval_id}/preview    owner  build the candidate model: before/after thresholds
POST /approvals/{approval_id}/approve    owner  apply it
POST /approvals/{approval_id}/reject     owner  nothing changes
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from ..deps import OwnerP
from ..services import approvals as svc

router = APIRouter(prefix="/approvals", tags=["approvals"])


class ApprovalNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


@router.get("")
def list_approvals(who: OwnerP, status: str = "pending") -> list[dict]:
    return svc.list_for(who, None if status == "all" else status)


@router.get("/{approval_id}/image")
def approval_image(approval_id: str, who: OwnerP) -> FileResponse:
    return FileResponse(svc.image_path(who, approval_id))


@router.post("/{approval_id}/preview")
def preview(approval_id: str, who: OwnerP) -> dict:
    return svc.preview(who, approval_id)


@router.post("/{approval_id}/approve")
def approve(approval_id: str, who: OwnerP, body: ApprovalNote | None = None) -> dict:
    return svc.approve(who, approval_id, body.note if body else None)


@router.post("/{approval_id}/reject")
def reject(approval_id: str, who: OwnerP, body: ApprovalNote | None = None) -> dict:
    return svc.reject(who, approval_id, body.note if body else None)
