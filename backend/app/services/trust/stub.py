"""Deterministic stub of the trust service. Owner: P2.

In-memory and process-local. Same shapes and the same rules as the real service:
  * the record must be a valid ScanRecordDraft (so shape errors show up on Day 1, not Day 5)
  * idempotent on idem_key; the same key with a different record raises DUPLICATE_REQUEST
  * appends to a locked batch raise BATCH_LOCKED (lock with contract_lock_batch() in tests)
  * timestamps come from a fixed clock, so runs are reproducible

Hashing and verification use the real canonical.py and hashchain.py, so a stub chain is a
real chain. Only the signature is fake (well-formed, but it does not verify).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ...config import get_settings
from ...core.errors import DomainError
from ...schemas.bundle import (
    Bundle,
    BundleManifest,
    Signature,
    SignatureCovers,
    VerifyResult,
)
from ...schemas.common import GENESIS_HASH
from ...schemas.rule_set import Rule, RuleSet
from ...schemas.scan_record import ScanRecord, ScanRecordDraft
from .hashchain import record_hash, verify

_CLOCK_START = datetime(2026, 1, 1, tzinfo=timezone.utc)

_chains: dict[str, list[dict[str, Any]]] = {}
_tips: dict[str, str] = {}
_idem: dict[str, tuple[str, dict[str, Any]]] = {}  # idem_key -> (record hash, draft)
_locked: set[str] = set()
_clock = 0


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _next_timestamp() -> str:
    global _clock
    t = _CLOCK_START + timedelta(seconds=_clock)
    _clock += 1
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


# ---- contract test hooks (tests/contract). impl.py exposes the same names. --------------

def contract_reset() -> None:
    """Forget every chain."""
    global _clock
    _chains.clear()
    _tips.clear()
    _idem.clear()
    _locked.clear()
    _clock = 0


def contract_open_batch(batch_id: str) -> None:
    _locked.discard(batch_id)


def contract_lock_batch(batch_id: str) -> None:
    _locked.add(batch_id)


def contract_records(batch_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _chains.get(batch_id, [])]


# ---- contract functions -------------------------------------------------------------------


def append_record(batch_id: str, record: dict[str, Any], idem_key: str) -> str:
    draft = ScanRecordDraft.model_validate(record).model_dump(mode="json")
    if draft["batch_id"] != batch_id:
        raise DomainError("BAD_SHAPE", "record.batch_id does not match batch_id")
    if idem_key in _idem:
        h, previous = _idem[idem_key]
        if previous != draft:
            raise DomainError("DUPLICATE_REQUEST", "idem_key reused for a different record")
        return h
    if batch_id in _locked:
        raise DomainError("BATCH_LOCKED", f"batch {batch_id} is not open")

    full = dict(draft)
    full["timestamp"] = _next_timestamp()
    full["prev_record_hash"] = _tips.get(batch_id, GENESIS_HASH)
    full = ScanRecord.model_validate(full).model_dump(mode="json")
    h = record_hash(full)

    _chains.setdefault(batch_id, []).append(full)
    _tips[batch_id] = h
    _idem[idem_key] = (h, draft)
    return h


def verify_chain(records: list[dict[str, Any]]) -> VerifyResult:
    return verify(records)  # pure function: the stub uses the real chain check


_STUB_PUBLIC_KEY = _sha256_hex(b"inspect-chain-stub-public-key")
_STUB_SIGNATURE = _sha256_hex(b"stub-sig-a") + _sha256_hex(b"stub-sig-b")
_STUB_FINGERPRINT = _sha256_hex(bytes.fromhex(_STUB_PUBLIC_KEY))[:16].upper()


def sign_batch(batch_id: str, owner: Any, password: str) -> Signature:
    """Fake but well-formed signature. It does NOT verify cryptographically."""
    covers = SignatureCovers(
        root=_tips.get(batch_id, GENESIS_HASH),
        rules=_sha256_hex(b"stub-rules"),
        manifest=_sha256_hex(b"stub-manifest"),
        lot=f"LOT-{batch_id}",
    )
    _locked.add(batch_id)
    return Signature(
        public_key=_STUB_PUBLIC_KEY,
        fingerprint=_STUB_FINGERPRINT,
        value=_STUB_SIGNATURE,
        covers=covers,
        signed_at="2026-01-01T00:00:00.000Z",
    )


def export_bundle(batch_id: str) -> Path:
    records = contract_records(batch_id)
    signature = sign_batch(batch_id, owner=None, password="")
    rules = RuleSet(
        version="stub-v1",
        provenance="buyer",
        source_sha256=_sha256_hex(b"stub-rules-source"),
        rules=[Rule(defect_type="stain", action="reject", max_area_pct="2.000000",
                    max_count=None, source="buyer")],
    )
    bundle = Bundle(
        manifest=BundleManifest(
            batch_id=batch_id,
            lot_id=signature.covers.lot,
            record_count=len(records),
            key_fingerprint=signature.fingerprint,
            images_included=False,
        ),
        records=records,
        signature=signature,
        rules=rules,
        report_manifest={"stub": True, "scanned": len(records)},
    )
    out_dir = get_settings().DATA_DIR / "bundles"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"stub-{batch_id}.json"
    path.write_text(json.dumps(bundle.model_dump(mode="json"), indent=2, ensure_ascii=False),
                    encoding="utf-8")
    return path
