"""Public-key helpers: fingerprints and signature VERIFICATION. Owner: P2.

Safe for any module to import (history importer, tests, verification code). It holds no
private key. Signing lives in signing.py, which only the sign-off route may import.
"""

from __future__ import annotations

import hashlib
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .canonical import canonical


def fingerprint(public_key_raw: bytes) -> str:
    """First 16 hex chars (upper case) of sha256(raw 32-byte public key). Contract C-004."""
    if len(public_key_raw) != 32:
        raise ValueError("Ed25519 public keys are 32 bytes")
    return hashlib.sha256(public_key_raw).hexdigest()[:16].upper()


def format_fingerprint(fp: str) -> str:
    """'3F9A12C08B7D44E1' -> '3F9A 12C0 8B7D 44E1' for display."""
    return " ".join(fp[i:i + 4] for i in range(0, len(fp), 4))


def covers_message(covers: dict[str, Any]) -> bytes:
    """The exact bytes that are signed: canonical(covers). Contract C-002."""
    return canonical(covers)


def verify_signature(public_key_hex: str, covers: dict[str, Any], signature_hex: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        key.verify(bytes.fromhex(signature_hex), covers_message(covers))
        return True
    except (InvalidSignature, ValueError):
        return False
