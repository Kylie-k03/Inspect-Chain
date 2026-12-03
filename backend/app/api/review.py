"""Batch Review Agent routes. Owner: P3. P3 Task 5.

POST /batches/{batch_id}/review          run the review, or return the cached one -> BatchReview
GET  /batches/{batch_id}/review/traces   the latest run's steps: every call, argument and output

Owner only (OwnerP): the review names operators and their override rates, so operators and
buyers are refused with 403 by the role guard; another unit's batch is 404 (get_or_404).
Open batches are refused with BAD_TRANSITION (409). A second POST for an unchanged batch
returns the cached review without calling Lyzr (agents/batch_review.py).
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from .. import agents
from ..core.errors import DomainError
from ..core.rbac import get_or_404
from ..db.models_buyer import ReviewTrace
from ..db.models_core import Batch
from ..db.session import SessionLocal
from ..deps import OwnerP
from ..schemas.batch_review import BatchReview

router = APIRouter(tags=["review"])


class TraceStep(BaseModel):
    run_id: str
    step: int
    kind: str
    tool: str | None
    args: Any
    output: Any
    credits_used: int | None
    created_at: str


def _completed_batch(batch_id: str, who) -> None:
    with SessionLocal() as s:
        status = get_or_404(s, Batch, batch_id, who).status
    if status == "open":
        raise DomainError("BAD_TRANSITION", f"batch {batch_id} is open: the review needs a "
                          "completed batch", {"status": status})


@router.post("/batches/{batch_id}/review", response_model=BatchReview)
def run_review(batch_id: str, who: OwnerP) -> BatchReview:
    _completed_batch(batch_id, who)
    return agents.review(batch_id)


@router.get("/batches/{batch_id}/review/traces", response_model=list[TraceStep])
def read_traces(batch_id: str, who: OwnerP) -> list[TraceStep]:
    _completed_batch(batch_id, who)
    with SessionLocal() as s:
        last = s.scalars(select(ReviewTrace).where(ReviewTrace.batch_id == batch_id,
                                                   ReviewTrace.unit_id == who.unit_id)
                         .order_by(ReviewTrace.id.desc())).first()
        if last is None:
            return []
        rows = s.scalars(select(ReviewTrace).where(ReviewTrace.run_id == last.run_id,
                                                   ReviewTrace.unit_id == who.unit_id)
                         .order_by(ReviewTrace.step)).all()
        return [TraceStep(run_id=r.run_id, step=r.step, kind=r.kind, tool=r.tool,
                          args=json.loads(r.args_json) if r.args_json else None,
                          output=json.loads(r.output_json) if r.output_json else None,
                          credits_used=r.credits_used, created_at=r.created_at) for r in rows]
