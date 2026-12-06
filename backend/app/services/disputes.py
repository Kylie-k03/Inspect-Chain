"""Disputes and scan lookup. Owner: P3 (Task 10, stretch).

lookup(who, serial=None, lot=None) -> LookupOut                  owner: find scans by serial or lot
open_dispute(who, batch_id, body) -> DisputeOut                  buyer (their batch) or owner
list_disputes(who, batch_id) -> list[DisputeOut]                 owner: all; buyer: their own
close_dispute(who, batch_id, body) -> DisputeOut                 owner

Lookup returns the SIGNED records' facts for each scan (verdicts, score, operator id, defect
type) and, when the full-resolution photo is stored on this server and still matches the
record's hash, a small thumbnail of the inspection region. It never searches other units.
Photo matching (finding a returned item by its picture) is not built: identical-looking items
cannot be told apart reliably (C-055), so a single "match" would mislead.
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from ..core.errors import DomainError
from ..core.rbac import Principal, Role, get_or_404, scoped
from ..db.models_buyer import Dispute
from ..db.models_core import Batch, Scan
from ..db.session import SessionLocal, WriteSession
from ..schemas.common import utc_now_ms
from .report import overlays
from .report.cards import image_for

MAX_RESULTS = 50
_TEXT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}$")


class ScanHit(BaseModel):
    serial_id: str
    batch_id: str
    lot_id: str
    batch_status: str
    timestamp: str
    operator_id: str
    ai_verdict: str
    final_verdict: str
    detector_score: str
    defect_type: str | None
    severity_pct: str
    thumbnail: str | None  # data: URI of the inspection region, or None (no photo on this server)


class LookupOut(BaseModel):
    query: str
    results: list[ScanHit]
    truncated: bool


class DisputeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str = Field(min_length=3, max_length=2000)
    serial_id: str | None = Field(default=None, max_length=64)

    @field_validator("description")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("describe the problem in a few words")
        return v


class DisputeClose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dispute_id: int = Field(ge=1)


class DisputeOut(BaseModel):
    id: int
    batch_id: str
    serial_id: str | None
    description: str
    status: Literal["open", "closed"]
    opened_by: Literal["buyer", "owner"]
    created_at: str


def _hit(rec: dict, batch: Batch, roi: dict | None) -> ScanHit:
    photo = image_for(batch.unit_id, rec["image_sha256_full"])
    thumb = None
    if photo is not None:
        try:
            thumb = overlays.data_uri(overlays.thumbnail(photo, roi, side=160))
        except Exception:  # noqa: BLE001 - unreadable file: no thumbnail
            thumb = None
    return ScanHit(serial_id=rec["serial_id"], batch_id=batch.batch_id, lot_id=batch.lot_id,
                   batch_status=batch.status, timestamp=rec["timestamp"], operator_id=rec["operator_id"],
                   ai_verdict=rec["ai_verdict"], final_verdict=rec["final_verdict"],
                   detector_score=rec["detector_score"], defect_type=rec["defect_type"],
                   severity_pct=rec["severity_pct"], thumbnail=thumb)


def lookup(who: Principal, serial: str | None = None, lot: str | None = None) -> LookupOut:
    if who.role != Role.OWNER:
        raise DomainError("FORBIDDEN", "only the owner can search scans")
    if (serial is None) == (lot is None):
        raise DomainError("BAD_SHAPE", "search by serial or by lot, not both")
    q = (serial or lot).strip()
    if not _TEXT.match(q):
        raise DomainError("BAD_SHAPE", "use letters, digits and - _ . : / only")
    with SessionLocal() as s:
        if serial is not None:
            rows = s.execute(scoped(Scan, who).where(Scan.serial_id == q).order_by(Scan.batch_id)
                             .limit(MAX_RESULTS + 1)).scalars().all()
        else:
            batch_ids = s.scalars(select(Batch.batch_id).where(Batch.unit_id == who.unit_id, Batch.lot_id == q))
            rows = s.execute(scoped(Scan, who).where(Scan.batch_id.in_(list(batch_ids)))
                             .order_by(Scan.batch_id, Scan.seq).limit(MAX_RESULTS + 1)).scalars().all()
        batches = {b.batch_id: b for b in s.scalars(select(Batch).where(
            Batch.unit_id == who.unit_id, Batch.batch_id.in_({r.batch_id for r in rows})))}
        hits = []
        for r in rows[:MAX_RESULTS]:
            b = batches[r.batch_id]
            hits.append(_hit(json.loads(r.record_json), b, json.loads(b.roi_json) if b.roi_json else None))
    return LookupOut(query=q, results=hits, truncated=len(rows) > MAX_RESULTS)


def _out(d: Dispute) -> DisputeOut:
    return DisputeOut(id=d.id, batch_id=d.batch_id, serial_id=d.serial_id, description=d.description,
                      status=d.status, opened_by="buyer" if d.created_by.startswith("buyer:") else "owner",
                      created_at=d.created_at)


def open_dispute(who: Principal, batch_id: str, body: DisputeIn) -> DisputeOut:
    if who.role not in (Role.OWNER, Role.BUYER):
        raise DomainError("FORBIDDEN", "only the buyer or the owner can open a dispute")
    with WriteSession.begin() as s:
        batch = get_or_404(s, Batch, batch_id, who)
        if body.serial_id is not None:
            found = s.scalar(select(Scan.serial_id).where(Scan.batch_id == batch_id, Scan.serial_id == body.serial_id))
            if found is None:
                raise DomainError("NOT_FOUND", f"item {body.serial_id} is not in batch {batch_id}")
        row = Dispute(unit_id=batch.unit_id, batch_id=batch_id, serial_id=body.serial_id,
                      description=body.description, status="open", created_by=who.actor_id,
                      created_at=utc_now_ms())
        s.add(row)
        s.flush()
        return _out(row)


def list_disputes(who: Principal, batch_id: str) -> list[DisputeOut]:
    with SessionLocal() as s:
        batch = get_or_404(s, Batch, batch_id, who)
        q = select(Dispute).where(Dispute.batch_id == batch_id, Dispute.unit_id == batch.unit_id)
        if who.role == Role.BUYER:
            q = q.where(Dispute.created_by == who.actor_id)
        return [_out(d) for d in s.scalars(q.order_by(Dispute.id))]


def close_dispute(who: Principal, batch_id: str, body: DisputeClose) -> DisputeOut:
    with WriteSession.begin() as s:
        batch = get_or_404(s, Batch, batch_id, who)
        d = s.scalar(select(Dispute).where(Dispute.id == body.dispute_id, Dispute.batch_id == batch_id,
                                           Dispute.unit_id == batch.unit_id))
        if d is None:
            raise DomainError("NOT_FOUND", f"dispute {body.dispute_id} not found")
        d.status = "closed"
        s.flush()
        return _out(d)
