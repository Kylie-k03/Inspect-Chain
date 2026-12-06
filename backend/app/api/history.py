"""Quality-history routes. Owner: P3. P3 Task 9.

POST /history/imports                    owner: add one of the unit's signed batches to the history
GET  /products/{product_id}/history      owner: the product's p-chart and rows
GET  /batches/{batch_id}/history         owner, or the buyer of that batch: its product's history
GET  /products/{product_id}/history.csv  the same rows as CSV (owner)
GET  /batches/{batch_id}/history.csv     the same rows as CSV (owner, or that batch's buyer)

?from=&to= take a date (YYYY-MM-DD, whole day) or a UTC timestamp; the window picks what is shown,
the chart's baselines always use the whole history. Another unit's product or batch, or a batch
other than the buyer's own, is 404 (get_or_404); operators get 403. The import verifies the
exported bundle against the root and key fingerprint stored at signing.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from ..core.rbac import Principal, Role, get_or_404
from ..db.models_core import Batch, Product
from ..db.session import SessionLocal
from ..deps import OwnerP, require_roles
from ..schemas.batch_stats import BatchStats
from ..services.history.importer import import_signed_batch
from ..services.history.view import HistoryOut, history_csv, product_history

router = APIRouter(tags=["history"])

OwnerOrBuyerP = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.BUYER))]
From = Annotated[str | None, Query(alias="from", max_length=40)]
To = Annotated[str | None, Query(alias="to", max_length=40)]


class HistoryImportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str = Field(min_length=1, max_length=64)


class HistoryImportOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["imported", "unchanged"]
    stats: BatchStats


@router.post("/history/imports", response_model=HistoryImportOut, response_model_by_alias=True)
def post_import(body: HistoryImportIn, who: OwnerP) -> HistoryImportOut:
    stats, created = import_signed_batch(body.batch_id, who)
    return HistoryImportOut(status="imported" if created else "unchanged", stats=stats)


@router.get("/products/{product_id}/history", response_model=HistoryOut, response_model_by_alias=True)
def get_product_history(product_id: str, who: OwnerP, date_from: From = None, date_to: To = None) -> HistoryOut:
    with SessionLocal() as s:
        get_or_404(s, Product, product_id, who)  # another unit's product: 404
    return product_history(who.unit_id, product_id, date_from, date_to)


@router.get("/batches/{batch_id}/history", response_model=HistoryOut, response_model_by_alias=True)
def get_batch_history(batch_id: str, who: OwnerOrBuyerP, date_from: From = None, date_to: To = None) -> HistoryOut:
    with SessionLocal() as s:
        batch = get_or_404(s, Batch, batch_id, who)  # other unit, or another batch's buyer: 404
        product_id = batch.product_id
    return product_history(who.unit_id, product_id, date_from, date_to)


def _csv(h: HistoryOut, name: str) -> Response:
    return Response(content=history_csv(h), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="history-{name}.csv"'})


@router.get("/products/{product_id}/history.csv", response_class=Response)
def get_product_history_csv(product_id: str, who: OwnerP, date_from: From = None, date_to: To = None) -> Response:
    with SessionLocal() as s:
        get_or_404(s, Product, product_id, who)
    return _csv(product_history(who.unit_id, product_id, date_from, date_to), product_id)


@router.get("/batches/{batch_id}/history.csv", response_class=Response)
def get_batch_history_csv(batch_id: str, who: OwnerOrBuyerP, date_from: From = None, date_to: To = None) -> Response:
    with SessionLocal() as s:
        product_id = get_or_404(s, Batch, batch_id, who).product_id
    return _csv(product_history(who.unit_id, product_id, date_from, date_to), product_id)
