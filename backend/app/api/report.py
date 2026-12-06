"""Audit report. Owner: P3. P3 Tasks 1-3.

GET /batches/{batch_id}/report               the PDF (application/pdf) when one was printed,
                                             else the HTML report (same content)
GET /batches/{batch_id}/report?format=html   always the HTML report (for viewing in the app)

Who: the batch's unit staff (owner, operator) and the buyer whose magic link is bound to this
batch. Anyone else gets 404, never 403 (get_or_404 through scoped()). Only a signed or amended
batch has a report; others get BAD_TRANSITION (409).

The files are the ones report.build() wrote after signing. If the requested one is missing (the
best-effort build after commit failed, or DATA_DIR was cleared) the report is built now. The
HTML is deterministic; a re-printed PDF has the same content. Cache-Control: no-store and nosniff
are set for every response by the app middleware.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response

from ..core.errors import DomainError
from ..core.rbac import get_or_404
from ..db.models_core import Batch
from ..db.session import SessionLocal
from ..deps import AnyP
from ..services import report
from ..services.report.builder import report_path

router = APIRouter(tags=["report"])

SIGNED_STATUSES = ("signed", "amended")
MEDIA = {".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".pdf": "application/pdf"}


@router.get("/batches/{batch_id}/report", response_class=Response,
            responses={200: {"content": {"application/pdf": {}, "text/html": {}}}})
def read_report(batch_id: str, who: AnyP,
                format: Literal["pdf", "html"] = Query("pdf")) -> Response:  # noqa: A002
    with SessionLocal() as s:
        batch = get_or_404(s, Batch, batch_id, who)  # other unit, or another batch's buyer: 404
        unit_id, status = batch.unit_id, batch.status
    if status not in SIGNED_STATUSES:
        raise DomainError("BAD_TRANSITION", f"batch {batch_id} is {status}: a report exists only "
                          "for a signed batch", {"status": status})
    html, pdf = report_path(unit_id, batch_id), report_path(unit_id, batch_id, ".pdf")
    if format == "html":
        path = html if html.exists() else None
    else:
        path = pdf if pdf.exists() else (html if html.exists() else None)
    if path is None:
        path = report.build(batch_id)  # through the switch: the stub writes a text file
        if format == "html" and path.suffix == ".pdf":
            path = html
    headers = {}
    if path.suffix == ".pdf":
        headers["Content-Disposition"] = f'inline; filename="report-{batch_id}.pdf"'
    return Response(content=path.read_bytes(), media_type=MEDIA.get(path.suffix, "text/plain"),
                    headers=headers)
