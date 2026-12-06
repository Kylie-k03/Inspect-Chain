"""Audit report page. Owner: P3. P3 Task 1.

GET /batches/{batch_id}/report -> text/html (page 1 until the PDF step in Task 3)

Who: the batch's unit staff (owner, operator) and the buyer whose magic link is bound to this
batch. Anyone else gets 404, never 403 (get_or_404 through scoped()). Only a signed or amended
batch has a report; others get BAD_TRANSITION (409).

The page is served from the file report.build() wrote after signing. If it is missing (the
best-effort build after commit failed, or DATA_DIR was cleared) it is built now; the builder is
deterministic, so every request returns the same bytes. Cache-Control: no-store and nosniff are
set for every response by the app middleware.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from ..core.errors import DomainError
from ..core.rbac import get_or_404
from ..db.models_core import Batch
from ..db.session import SessionLocal
from ..services import report
from ..services.report.builder import report_path
from ..deps import AnyP

router = APIRouter(tags=["report"])

SIGNED_STATUSES = ("signed", "amended")
MEDIA = {".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


@router.get("/batches/{batch_id}/report", response_class=Response,
            responses={200: {"content": {"text/html": {}}}})
def read_report(batch_id: str, who: AnyP) -> Response:
    with SessionLocal() as s:
        batch = get_or_404(s, Batch, batch_id, who)  # other unit, or another batch's buyer: 404
        unit_id, status = batch.unit_id, batch.status
    if status not in SIGNED_STATUSES:
        raise DomainError("BAD_TRANSITION", f"batch {batch_id} is {status}: a report exists only "
                          "for a signed batch", {"status": status})
    path = report_path(unit_id, batch_id)
    if not path.exists():
        path = report.build(batch_id)  # through the switch: the stub writes a text file
    return Response(content=path.read_bytes(), media_type=MEDIA.get(path.suffix, "text/plain"))
