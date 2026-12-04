"""Quality-history importer. Owner: P3. P3 Task 9.

import_bundle(path, *, unit_id, created_by, buyer_root, expected_fingerprint) -> BatchStats
    contract 3.3 (history.import_bundle), with the keyword arguments of C-058
import_signed_batch(batch_id, who) -> (BatchStats, created)
    the server's own signed batch, exported by P2's trust.export_bundle

Verifies first: the bundle must pass P2's verify_bundle() WITH the buyer-held root and the
expected key fingerprint. Both are required and never taken from the bundle itself: without
them a bundle that was edited, re-chained and re-signed with another key passes every other
check (verifier/sample_bundle/bundle_resigned.json).

Idempotent: a bundle already stored for (unit_id, batch_id, bundle_sha256) is returned as it is,
and neither table changes.

Refused bundles (unreadable, failing verification, signed_at before the last record, records
that cannot be counted) get a "refused" history_imports row and never a batch_stats row. The
audit row is written in its OWN transaction, committed when its `with WriteSession.begin()`
block exits, BEFORE the DomainError is raised; a successful import writes in a separate, later
transaction. So the refusal has nothing to roll back and the audit row survives the exception.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...core.errors import DomainError
from ...core.rbac import Principal
from ...db.models_buyer import BatchStatsRow, HistoryImport
from ...db.models_core import Batch, SignatureRow
from ...db.session import SessionLocal, WriteSession
from ...schemas.batch_stats import BatchStats
from ...schemas.common import utc_now_ms
from .. import trust
from ..trust.bundle_verify import verify_bundle
from .stats import build_stats, from_row, to_row

IMPORT_STATUSES_FROM = ("signed", "amended")


def _refuse(unit_id: str, created_by: str, sha: str, batch_id: str | None, code: str, message: str,
            details: dict[str, Any] | None = None) -> DomainError:
    """Commit a "refused" audit row in its own transaction, then hand back the error to raise."""
    with WriteSession.begin() as s:  # commits on leaving the block, before anything is raised
        s.add(HistoryImport(unit_id=unit_id, batch_id=batch_id, bundle_sha256=sha, status="refused",
                            reason=f"{code}: {message}"[:2000], created_by=created_by, created_at=utc_now_ms()))
    return DomainError(code, message, details or {})


def _stored(unit_id: str, batch_id: str, sha: str) -> BatchStats | None:
    with SessionLocal() as s:
        row = s.scalars(select(BatchStatsRow).where(BatchStatsRow.unit_id == unit_id,
                                                    BatchStatsRow.batch_id == batch_id,
                                                    BatchStatsRow.bundle_sha256 == sha)).first()
        return from_row(row) if row else None


def _read(path: Path) -> bytes:
    p = Path(path)
    if p.is_dir():  # trust.export_bundle returns the folder
        p = p / "bundle.json"
    return p.read_bytes()


def _import(path: Path, *, unit_id: str, created_by: str, buyer_root: str,
            expected_fingerprint: str) -> tuple[BatchStats, bool]:
    try:
        raw = _read(path)
    except OSError as exc:
        raise _refuse(unit_id, created_by, hashlib.sha256(b"").hexdigest(), None, "BAD_SHAPE",
                      "the bundle file cannot be read", {"error": type(exc).__name__}) from exc
    sha = hashlib.sha256(raw).hexdigest()
    try:
        bundle = json.loads(raw.decode("utf-8"))
        batch_id = bundle["manifest"]["batch_id"] if isinstance(bundle, dict) else None
        if not isinstance(batch_id, str):
            raise ValueError("no batch_id")
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
        raise _refuse(unit_id, created_by, sha, None, "BAD_SHAPE", "the file is not a readable bundle") from exc

    if not (buyer_root or "").strip() or not (expected_fingerprint or "").strip():
        raise _refuse(unit_id, created_by, sha, batch_id, "VERIFY_FAILED",
                      "the buyer-held root and the expected key fingerprint are both required")
    try:
        report = verify_bundle(bundle, buyer_root=buyer_root, expected_fingerprint=expected_fingerprint)
    except Exception as exc:  # a malformed bundle must be refused, never half-imported
        raise _refuse(unit_id, created_by, sha, batch_id, "VERIFY_FAILED",
                      "the bundle could not be checked", {"error": type(exc).__name__}) from exc
    if not report.ok:
        failed = [f"{c.id}: {c.detail}" for c in report.checks if c.status == "fail"]
        raise _refuse(unit_id, created_by, sha, batch_id, "VERIFY_FAILED",
                      "the bundle failed verification: " + "; ".join(failed), {"failed": failed})

    last_scan = max((r["timestamp"] for r in bundle["records"]), default=None)
    if last_scan and bundle["signature"]["signed_at"] < last_scan:
        raise _refuse(unit_id, created_by, sha, batch_id, "VERIFY_FAILED",
                      "signed_at is earlier than the last record", {"signed_at": bundle["signature"]["signed_at"],
                                                                    "last_record": last_scan})
    try:
        stats = build_stats(bundle, sha)
    except DomainError as exc:
        raise _refuse(unit_id, created_by, sha, batch_id, exc.code.value, exc.message, exc.details) from exc

    existing = _stored(unit_id, batch_id, sha)
    if existing is not None:
        return existing, False  # idempotent: nothing written
    now = utc_now_ms()
    try:
        with WriteSession.begin() as s:
            s.add(to_row(stats, unit_id, now))
            s.add(HistoryImport(unit_id=unit_id, batch_id=batch_id, bundle_sha256=sha, status="imported",
                                reason=None, created_by=created_by, created_at=now))
    except IntegrityError:  # the same bundle raced in: the stored row is the answer
        stored = _stored(unit_id, batch_id, sha)
        if stored is None:
            raise
        return stored, False
    return stats, True


def import_bundle(path: Path, *, unit_id: str, created_by: str, buyer_root: str,
                  expected_fingerprint: str) -> BatchStats:
    """Contract 3.3 (C-058). Verifies first; idempotent; refused bundles raise and are logged."""
    return _import(path, unit_id=unit_id, created_by=created_by, buyer_root=buyer_root,
                   expected_fingerprint=expected_fingerprint)[0]


def import_signed_batch(batch_id: str, who: Principal) -> tuple[BatchStats, bool]:
    """Import one of the caller's own signed batches. The expected root and fingerprint come from
    what the server stored at signing (Batch.chain_tip, SignatureRow.fingerprint), not from the
    exported file. Returns (stats, created)."""
    with SessionLocal() as s:
        batch = s.get(Batch, batch_id)
        if batch is None or batch.unit_id != who.unit_id:
            raise DomainError("NOT_FOUND", f"batch {batch_id} not found")
        if batch.status not in IMPORT_STATUSES_FROM:
            raise DomainError("BAD_TRANSITION", f"batch {batch_id} is {batch.status}: only a signed "
                              "batch can join the history", {"status": batch.status})
        sig = s.get(SignatureRow, batch_id)
        root, fingerprint = batch.chain_tip, sig.fingerprint if sig else ""
    if not root or not fingerprint:
        raise DomainError("VERIFY_FAILED", f"batch {batch_id} has no stored root or signature")
    folder = trust.export_bundle(batch_id)
    return _import(Path(folder), unit_id=who.unit_id, created_by=who.actor_id, buyer_root=root,
                   expected_fingerprint=fingerprint)
