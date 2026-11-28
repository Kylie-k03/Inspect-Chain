"""Trust service interface (Section 3.3). Provider: P2. Switch: USE_STUBS_TRUST.

Call these functions, never stub.py or impl.py directly.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...core.switch import resolve

if TYPE_CHECKING:
    from ...schemas.bundle import Signature, VerifyResult


def append_record(batch_id: str, record: dict[str, Any], idem_key: str) -> str:
    """Append a ScanRecordDraft (as a dict) to the batch chain and return the record hash.

    Transactional and idempotent on idem_key. Sets `timestamp` and `prev_record_hash`.
    Raises DomainError BATCH_LOCKED if the batch is not open, DUPLICATE_REQUEST if the key
    was used for a different record.
    """
    return resolve("trust", "append_record")(batch_id, record, idem_key)


def verify_chain(records: list[dict[str, Any]]) -> "VerifyResult":
    """Recompute every hash and link. Same logic as verifier/verify.js."""
    return resolve("trust", "verify_chain")(records)


def sign_batch(batch_id: str, owner: Any, password: str) -> "Signature":
    """Sign a completed batch. Calls report.manifest() BEFORE signing. Locks the batch."""
    return resolve("trust", "sign_batch")(batch_id, owner, password)


def export_bundle(batch_id: str) -> Path:
    """Write the signed bundle for a signed batch and return its path."""
    return resolve("trust", "export_bundle")(batch_id)
