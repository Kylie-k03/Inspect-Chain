"""Buyer re-scan routes. Owner: P3. P3 Task 8.

POST /batches/{batch_id}/rescan    buyer only: 5-10 received items, 1-3 frames each -> RescanResult
GET  /batches/{batch_id}/rescans   owner: every result; buyer: the results their own link made

The buyer's magic link names one batch: another batch, or another unit's, is 404 (get_or_404).
Operators get 403. Multipart form of the POST:
    frames   the frames of every scanned item, in item order
    items    JSON list, one per received item: {"frames": 1-3, "excluded": false} or
             {"frames": 0, "excluded": true} for an item damaged in transit
    camera   JSON {"label", "width", "height"}, as P1's scan form sends it
Every result is labelled "small-sample check". The signed batch is never edited.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile

from ..core.rbac import Principal, Role, get_or_404
from ..db.models_core import Batch
from ..db.session import SessionLocal
from ..deps import BuyerP, require_roles
from ..schemas.rescan_result import RescanResult
from ..services.rescan import service as svc

router = APIRouter(tags=["rescan"])

OwnerOrBuyerP = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.BUYER))]


def _check(batch_id: str, who: Principal) -> None:
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)  # other unit, or another batch's buyer: 404


@router.post("/batches/{batch_id}/rescan", response_model=RescanResult)
def post_rescan(
    batch_id: str,
    who: BuyerP,
    items: Annotated[str, Form()],
    camera: Annotated[str, Form()],
    frames: Annotated[list[UploadFile], File()] = [],  # noqa: B006  (FastAPI form default)
) -> RescanResult:
    _check(batch_id, who)
    req = svc.parse_request(items, camera)
    limit = svc.MAX_ITEMS * svc.MAX_FRAMES_PER_ITEM
    data = [f.file.read(svc.MAX_IMAGE_BYTES + 1) for f in frames[: limit + 1]]
    return svc.run_rescan(who, batch_id, req, data)


@router.get("/batches/{batch_id}/rescans", response_model=list[svc.RescanOut])
def get_rescans(batch_id: str, who: OwnerOrBuyerP) -> list[svc.RescanOut]:
    _check(batch_id, who)
    return svc.list_rescans(who, batch_id)
