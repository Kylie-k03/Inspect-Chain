"""Signature, verification result and the signed bundle (Section 3.3, blueprint 17.3). Owner: P2.

What the signature covers (contract C-002): Ed25519 over canonical(SignatureCovers),
the same canonical() bytes the JavaScript verifier rebuilds. Never json.dumps() directly.

The bundle keeps records as raw dicts on purpose: the verifier must hash exactly the bytes
that were shipped, not a re-serialised model (a tampered record may even have extra keys).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from .common import Sha256Hex, UtcTimestamp
from .rule_set import RuleSet

BUNDLE_FORMAT_VERSION = "1"

Fingerprint = Annotated[str, StringConstraints(pattern=r"^[0-9A-F]{16}$")]
"""First 16 hex chars (upper case) of sha256(raw public key). Shown grouped: 3F9A 12C0 8B7D 44E1.
Proposed in place of the blueprint's 8 chars (32 bits is too weak to compare). C-004."""

HexBytes32 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
HexBytes64 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{128}$")]


class SignatureCovers(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    root: Sha256Hex  # chain tip of the batch
    rules: Sha256Hex  # sha256(canonical(rule set))
    manifest: Sha256Hex  # sha256(canonical(report manifest)), built BEFORE signing
    lot: str  # consignment / lot ID, so a report cannot be reused for another lot


class Signature(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algorithm: Literal["ed25519"] = "ed25519"
    public_key: HexBytes32  # raw 32-byte Ed25519 public key, hex
    fingerprint: Fingerprint
    value: HexBytes64  # raw 64-byte signature, hex
    covers: SignatureCovers
    signed_at: UtcTimestamp


VerifyCheck = Literal["records", "chain", "root", "signature", "manifest_hash", "manifest_counts", "buyer_root"]


class VerifyResult(BaseModel):
    """Returned by trust.verify_chain() and by the bundle verifier. Same logic as verify.js."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    failed_check: VerifyCheck | None = None
    failed_index: int | None = None  # index of the first failing record, when relevant
    reason: str | None = None
    tip: Sha256Hex | None = None  # recomputed chain tip (when the chain is intact)


class BundleManifest(BaseModel):
    """manifest.json: what is in the bundle."""

    model_config = ConfigDict(extra="forbid")

    format_version: str = BUNDLE_FORMAT_VERSION
    batch_id: str
    lot_id: str
    record_count: int
    key_fingerprint: Fingerprint
    images_included: bool


class Bundle(BaseModel):
    """bundle.json: the single file the static verifier loads (bundle.zip also holds it)."""

    model_config = ConfigDict(extra="forbid")

    manifest: BundleManifest
    records: list[dict[str, Any]]  # raw records in chain order, hashed as shipped
    signature: Signature
    rules: RuleSet
    report_manifest: dict[str, Any]  # schema owned by P3 (schemas/report_manifest.py)
    review: dict[str, Any] | None = None  # advisory, NOT covered by the signature
    rescan_config: dict[str, Any] | None = None  # see contract log C-012
    amendments: list[dict[str, Any]] = []  # signed amendments after sign-off (C-040)


CheckStatus = Literal["pass", "fail", "skip"]


class BundleCheck(BaseModel):
    id: Literal["bundle", "records", "chain", "signature", "manifest", "buyer", "amendments"]
    title: str
    status: CheckStatus
    detail: str


class BundleReport(BaseModel):
    """Result of verifying a bundle. Same checks, ids and statuses as verifier/src/verify.js."""

    ok: bool
    label: Literal["Records Intact", "Records NOT intact"]
    checks: list[BundleCheck]
    failed_index: int | None = None
    failed_serial: str | None = None
    tip: str | None = None
    flags: list[str] = []
    notes: list[str] = []

    def status(self, check_id: str) -> str | None:
        return next((c.status for c in self.checks if c.id == check_id), None)
