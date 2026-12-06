"""Buyer portal routes. Owner: P3 (Task 10).

GET  /buyer/portal                  buyer: their batch's signed summary, links to the report,
                                    bundle, re-scan and history, and their latest decision
POST /batches/{batch_id}/outcome    buyer: {"decision": "accepted" | "rejected", "notes": "..."}
GET  /batches/{batch_id}/outcomes   owner: every decision; buyer: the ones their link made

The magic link names one batch: another batch or unit is 404 (get_or_404). Staff get 403 on the
buyer-only routes, operators on the list. The signed batch is never edited.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from ..core.rbac import Principal, Role
from ..deps import BuyerP, require_roles
from ..services import buyer_portal as svc

router = APIRouter(tags=["buyer"])

OwnerOrBuyerP = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.BUYER))]


@router.get("/buyer/portal", response_model=svc.PortalOut)
def get_portal(who: BuyerP) -> svc.PortalOut:
    return svc.portal(who)


@router.post("/batches/{batch_id}/outcome", response_model=svc.OutcomeOut, status_code=201)
def post_outcome(batch_id: str, body: svc.OutcomeIn, who: BuyerP) -> svc.OutcomeOut:
    return svc.record_outcome(who, batch_id, body)


@router.get("/batches/{batch_id}/outcomes", response_model=list[svc.OutcomeOut])
def get_outcomes(batch_id: str, who: OwnerOrBuyerP) -> list[svc.OutcomeOut]:
    return svc.list_outcomes(who, batch_id)
