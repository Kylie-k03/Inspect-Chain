"""Concurrency-safe, idempotent chain append. Owner: P2. P2 Task 3.

append_record() runs ONE transaction that holds SQLite's write lock from the start
(BEGIN IMMEDIATE via WriteSession):

    look up idem_key -> check batch is open -> read tip -> link -> hash -> insert -> move tip

so two concurrent appends can never read the same tip, the scan row and the new tip commit
or roll back together, and a retried request returns the original hash. As a second line of
defence the scans table refuses two records with the same predecessor in one batch.
"""

from __future__ import annotations

import json
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from ...core.errors import DomainError
from ...db.models_core import Batch, Scan
from ...db.session import SessionLocal, WriteSession
from ...schemas.common import GENESIS_HASH, utc_now_ms
from ...schemas.scan_record import ScanRecord, ScanRecordDraft
from .canonical import canonical, canonical_sha256, sha256_hex

LOCK_RETRIES = 5
LOCK_BACKOFF_S = 0.05


def _before_commit(session: Session, scan: Scan) -> None:
    """Test seam: called after the insert and tip update, before commit. No-op in the app."""


def append_record(batch_id: str, record: dict[str, Any], idem_key: str) -> str:
    """Append a ScanRecordDraft to the batch chain and return the new record's hash.

    Sets `timestamp` (server UTC) and `prev_record_hash`. Idempotent on idem_key: the same key
    with the same draft returns the same hash; with a different draft it raises
    DUPLICATE_REQUEST. Raises NOT_FOUND for an unknown batch and BATCH_LOCKED unless open.
    """
    draft = ScanRecordDraft.model_validate(record).model_dump(mode="json")
    if draft["batch_id"] != batch_id:
        raise DomainError("BAD_SHAPE", "record.batch_id does not match batch_id",
                          {"batch_id": batch_id, "record_batch_id": draft["batch_id"]})
    draft_digest = canonical_sha256(draft)

    for attempt in range(LOCK_RETRIES):
        try:
            return _append_once(batch_id, draft, draft_digest, idem_key)
        except OperationalError as exc:
            # busy_timeout already waited; only retry genuine lock contention
            if "locked" not in str(exc).lower() or attempt == LOCK_RETRIES - 1:
                raise
            time.sleep(LOCK_BACKOFF_S * (attempt + 1))
    raise AssertionError("unreachable")


def _append_once(batch_id: str, draft: dict[str, Any], draft_digest: str, idem_key: str) -> str:
    try:
        with WriteSession.begin() as s:  # BEGIN IMMEDIATE ... COMMIT (or ROLLBACK on error)
            existing = s.scalar(select(Scan).where(Scan.idem_key == idem_key))
            if existing is not None:
                if existing.draft_sha256 != draft_digest:
                    raise DomainError("DUPLICATE_REQUEST",
                                      "idem_key was already used for a different record",
                                      {"idem_key": idem_key, "serial_id": existing.serial_id})
                return existing.record_hash

            batch = s.get(Batch, batch_id)
            if batch is None:
                raise DomainError("NOT_FOUND", f"batch {batch_id} does not exist")
            if batch.status != "open":
                raise DomainError("BATCH_LOCKED", f"batch {batch_id} is {batch.status}",
                                  {"status": batch.status})

            full = dict(draft)
            full["timestamp"] = utc_now_ms()
            full["prev_record_hash"] = batch.chain_tip or GENESIS_HASH
            full = ScanRecord.model_validate(full).model_dump(mode="json")
            text = canonical(full)
            h = sha256_hex(text)

            scan = Scan(
                unit_id=batch.unit_id, batch_id=batch_id, seq=batch.record_count,
                record_hash=h, prev_record_hash=full["prev_record_hash"],
                record_json=text.decode("utf-8"), idem_key=idem_key, draft_sha256=draft_digest,
                serial_id=full["serial_id"], operator_id=full["operator_id"],
                timestamp=full["timestamp"], ai_verdict=full["ai_verdict"],
                final_verdict=full["final_verdict"],
            )
            s.add(scan)
            batch.chain_tip = h
            batch.record_count += 1
            s.flush()
            _before_commit(s, scan)
            return h
    except IntegrityError as exc:
        msg = str(exc.orig).lower()
        if "serial_id" in msg:
            raise DomainError("DUPLICATE_REQUEST",
                              f"serial {draft['serial_id']} is already recorded in {batch_id}") from exc
        raise


def records_for_batch(batch_id: str, session: Session | None = None) -> list[dict[str, Any]]:
    """The batch's records in chain order, exactly as hashed (parsed from record_json)."""
    own = session is None
    s = session or SessionLocal()
    try:
        rows = s.scalars(select(Scan.record_json).where(Scan.batch_id == batch_id)
                         .order_by(Scan.seq)).all()
        return [json.loads(r) for r in rows]
    finally:
        if own:
            s.close()
