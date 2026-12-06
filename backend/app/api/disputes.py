"""Disputes and scan lookup routes. Owner: P3 (Task 10, stretch).

GET  /lookup/scans?serial=... | ?lot=...    owner: the unit's scans by serial or lot code
POST /batches/{batch_id}/disputes           buyer (their batch) or owner: {"description", "serial_id"?}
GET  /batches/{batch_id}/disputes           owner: all; buyer: the ones their link opened
POST /batches/{batch_id}/disputes/close     owner: {"dispute_id"}

Another unit's batch, or another batch for a buyer, is 404. Operators get 403.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from ..core.rbac import Principal, Role
from ..deps import OwnerP, require_roles
from ..services import disputes as svc

router = APIRouter(tags=["disputes"])

OwnerOrBuyerP = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.BUYER))]


@router.get("/lookup/scans", response_model=svc.LookupOut)  # not under /scans/: that is /scans/{serial}
def scan_lookup(who: OwnerP, serial: Annotated[str | None, Query(max_length=100)] = None,
                lot: Annotated[str | None, Query(max_length=100)] = None) -> svc.LookupOut:
    return svc.lookup(who, serial=serial, lot=lot)


@router.post("/batches/{batch_id}/disputes", response_model=svc.DisputeOut, status_code=201)
def post_dispute(batch_id: str, body: svc.DisputeIn, who: OwnerOrBuyerP) -> svc.DisputeOut:
    return svc.open_dispute(who, batch_id, body)


@router.get("/batches/{batch_id}/disputes", response_model=list[svc.DisputeOut])
def get_disputes(batch_id: str, who: OwnerOrBuyerP) -> list[svc.DisputeOut]:
    return svc.list_disputes(who, batch_id)


@router.post("/batches/{batch_id}/disputes/close", response_model=svc.DisputeOut)
def post_close(batch_id: str, body: svc.DisputeClose, who: OwnerP) -> svc.DisputeOut:
    return svc.close_dispute(who, batch_id, body)
