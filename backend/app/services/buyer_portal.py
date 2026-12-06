"""Buyer portal: one page for the batch a buyer's magic link names. Owner: P3 (Task 10).

portal(who) -> PortalOut                                   buyer: their batch, from the SIGNED manifest
record_outcome(who, batch_id, decision, notes) -> OutcomeOut    buyer: accepted / rejected, with notes
list_outcomes(who, batch_id) -> list[OutcomeOut]            owner: all; buyer: their own link's

Every figure on the portal comes from the signed report manifest (what the owner signed), never
from a recount. The buyer's decision is stored in buyer_outcomes and never touches the signed
batch. Notes are the buyer's free text: kept as data, shown to the owner, never sent to an agent.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from ..core.errors import DomainError
from ..core.rbac import Principal, Role, get_or_404
from ..db.models_buyer import BuyerOutcome, Rescan
from ..db.models_core import Batch, SignatureRow
from ..db.session import SessionLocal, WriteSession
from ..schemas.common import SixDec, utc_now_ms

SIGNED = ("signed", "amended")
MAX_NOTES = 2000


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["accepted", "rejected"]
    notes: str | None = Field(default=None, max_length=MAX_NOTES)

    @field_validator("notes")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None


class OutcomeOut(BaseModel):
    id: int
    batch_id: str
    decision: Literal["accepted", "rejected"]
    notes: str | None
    by: Literal["buyer"] = "buyer"
    created_at: str


class PortalFigures(BaseModel):
    batch_size: int | None
    scanned: int | None
    passed: int | None
    failed: int | None
    defect_rate: SixDec | None
    coverage: SixDec | None


class PortalLinks(BaseModel):
    report_pdf: str
    report_html: str
    bundle: str
    rescans: str
    rescan: str
    history: str


class PortalOut(BaseModel):
    batch_id: str
    lot_id: str
    product_id: str | None
    status: str
    seeded: bool
    signed_at: str
    key_fingerprint: str
    root: str
    decision: str | None  # the dispatch decision the owner signed: ready / hold / re_inspect
    reasons: list[str]
    figures: PortalFigures
    rescans: int
    latest_rescan: str | None  # outcome of the newest re-scan made with this link
    my_outcome: OutcomeOut | None
    links: PortalLinks


def _out(r: BuyerOutcome) -> OutcomeOut:
    return OutcomeOut(id=r.id, batch_id=r.batch_id, decision=r.decision, notes=r.notes, created_at=r.created_at)


def _signed_batch(s, who: Principal, batch_id: str) -> tuple[Batch, SignatureRow]:
    batch = get_or_404(s, Batch, batch_id, who)  # other unit, or another batch's buyer: 404
    sig = s.get(SignatureRow, batch_id)
    if batch.status not in SIGNED or sig is None:
        raise DomainError("BAD_TRANSITION", f"batch {batch_id} is {batch.status}: the buyer portal "
                          "shows signed batches only", {"status": batch.status})
    return batch, sig


def portal(who: Principal) -> PortalOut:
    if who.role != Role.BUYER or not who.batch_id:
        raise DomainError("FORBIDDEN", "the buyer portal opens from a buyer link")
    bid = who.batch_id
    with SessionLocal() as s:
        batch, sig = _signed_batch(s, who, bid)
        m = json.loads(sig.manifest_json)
        covers = json.loads(sig.covers_json)
        mine = select(Rescan).where(Rescan.batch_id == bid, Rescan.unit_id == batch.unit_id,
                                    Rescan.created_by == who.actor_id)
        n_rescans = s.scalar(select(func.count()).select_from(mine.subquery()))
        latest = s.scalars(mine.order_by(Rescan.id.desc()).limit(1)).first()
        outcome = s.scalars(select(BuyerOutcome).where(
            BuyerOutcome.batch_id == bid, BuyerOutcome.unit_id == batch.unit_id,
            BuyerOutcome.created_by == who.actor_id).order_by(BuyerOutcome.id.desc()).limit(1)).first()
        dispatch = m.get("dispatch") or {}
        return PortalOut(
            batch_id=bid, lot_id=batch.lot_id, product_id=batch.product_id, status=batch.status,
            seeded=bool(m.get("seeded", batch.seeded)), signed_at=sig.signed_at,
            key_fingerprint=sig.fingerprint, root=covers.get("root", ""),
            decision=dispatch.get("decision"), reasons=list(dispatch.get("reasons", [])),
            figures=PortalFigures(batch_size=m.get("batch_size"), scanned=m.get("scanned"), passed=m.get("pass"),
                                  failed=m.get("fail"), defect_rate=m.get("defect_rate"),
                                  coverage=m.get("coverage")),
            rescans=n_rescans or 0, latest_rescan=latest.outcome if latest else None,
            my_outcome=_out(outcome) if outcome else None,
            links=PortalLinks(report_pdf=f"/batches/{bid}/report", report_html=f"/batches/{bid}/report?format=html",
                              bundle=f"/batches/{bid}/bundle", rescans=f"/batches/{bid}/rescans",
                              rescan=f"/batches/{bid}/rescan", history=f"/batches/{bid}/history"))


def record_outcome(who: Principal, batch_id: str, body: OutcomeIn) -> OutcomeOut:
    """A new row each time: the newest is the buyer's current decision, older ones stay as history."""
    with WriteSession.begin() as s:
        batch, _ = _signed_batch(s, who, batch_id)
        row = BuyerOutcome(unit_id=batch.unit_id, batch_id=batch_id, decision=body.decision, notes=body.notes,
                           created_by=who.actor_id, created_at=utc_now_ms())
        s.add(row)
        s.flush()
        return _out(row)


def list_outcomes(who: Principal, batch_id: str) -> list[OutcomeOut]:
    with SessionLocal() as s:
        batch = get_or_404(s, Batch, batch_id, who)
        q = select(BuyerOutcome).where(BuyerOutcome.batch_id == batch_id, BuyerOutcome.unit_id == batch.unit_id)
        if who.role == Role.BUYER:
            q = q.where(BuyerOutcome.created_by == who.actor_id)
        return [_out(r) for r in s.scalars(q.order_by(BuyerOutcome.id))]
