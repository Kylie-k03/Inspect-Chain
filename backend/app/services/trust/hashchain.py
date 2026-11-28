"""Hash chain over scan records. Owner: P2. Same logic as verifier/verify.js.

Each record carries `prev_record_hash`, the hash of the record before it ("0" * 64 for the
first). A record's hash is sha256(canonical(record)) over every field, the link included.
Editing any record therefore breaks the link in the record after it, and every later hash.

These are pure functions over dicts. Persistence and locking live in append.py (Task 3).
"""

from __future__ import annotations

from typing import Any

from ...schemas.bundle import VerifyResult
from ...schemas.common import GENESIS_HASH
from .canonical import CanonicalError, canonical_sha256


def record_hash(record: dict[str, Any]) -> str:
    return canonical_sha256(record)


def link(tip: str, record: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Return (a copy of record with prev_record_hash = tip, its hash). Never mutates the input."""
    linked = dict(record)
    linked["prev_record_hash"] = tip
    return linked, record_hash(linked)


def build_chain(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
    """Link records in order from the genesis hash. Returns (linked records, tip)."""
    tip, out = GENESIS_HASH, []
    for r in records:
        linked, tip = link(tip, r)
        out.append(linked)
    return out, tip


def _label(records: list[dict[str, Any]], i: int) -> str:
    serial = records[i].get("serial_id") if isinstance(records[i], dict) else None
    return f"record {i}" + (f" ({serial})" if serial else "")


def verify(records: list[dict[str, Any]]) -> VerifyResult:
    """Recompute every hash and link.

    On failure, failed_index points at the record whose content no longer matches the
    chain: for a naive edit of record i, that is i (detected through the link in record i+1).
    An edit to the LAST record cannot be seen by the chain alone; it changes the tip, which the
    caller compares with the signed root and the buyer-held root.
    """
    tip = GENESIS_HASH
    for i, r in enumerate(records):
        if not isinstance(r, dict):
            return VerifyResult(ok=False, failed_check="records", failed_index=i,
                                reason=f"{_label(records, i)} is not a JSON object")
        if r.get("prev_record_hash") != tip:
            if i == 0:
                return VerifyResult(
                    ok=False, failed_check="chain", failed_index=0,
                    reason=f"{_label(records, 0)} does not start from the genesis hash",
                )
            return VerifyResult(
                ok=False, failed_check="chain", failed_index=i - 1,
                reason=(f"{_label(records, i - 1)} was altered: its hash no longer matches "
                        f"the link stored in {_label(records, i)}"),
            )
        try:
            tip = record_hash(r)
        except CanonicalError as exc:
            return VerifyResult(ok=False, failed_check="records", failed_index=i,
                                reason=f"{_label(records, i)} cannot be hashed: {exc}")
    return VerifyResult(ok=True, tip=tip)


def tip_of(records: list[dict[str, Any]]) -> str:
    """Chain tip (root hash) without checking links. Use verify() when the input is untrusted."""
    return record_hash(records[-1]) if records else GENESIS_HASH
