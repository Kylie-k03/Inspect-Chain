"""Ed25519 signing and the unit signing key. Owner: P2.

RESTRICTED IMPORT. In the app only services/trust/signoff.py may import this module, and only
api/signoff.py may call sign-off functions (tests/p2/test_import_guard.py enforces it).
scripts/seed_demo.py uses it for the seeded demo key.

Key storage: one key per unit at <DATA_DIR>/keys/<unit_id>.pem, PKCS#8 encrypted with the
password of the owner who created it (cryptography's BestAvailableEncryption). Only the public
half is stored in the database. The private key exists unencrypted only in memory, while one
signing request runs.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
)

from ...config import get_settings
from ...core.errors import DomainError
from ...schemas.bundle import Signature, SignatureCovers
from .keys import covers_message, fingerprint


def demo_private_key(label: str) -> Ed25519PrivateKey:
    """Deterministic key derived from a label. FOR SEEDED DEMO DATA ONLY, never for real batches.

    Ed25519 signatures are deterministic too, so seeded bundles are byte-for-byte reproducible.
    """
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(label.encode("utf-8")).digest())


def public_key_raw(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


# ---- key files ----------------------------------------------------------------------------

def key_path(unit_id: str) -> Path:
    return get_settings().DATA_DIR / "keys" / f"{unit_id}.pem"


def store_key(unit_id: str, private_key: Ed25519PrivateKey, password: str) -> Path:
    """Write the key encrypted with `password`. Refuses to overwrite an existing key."""
    path = key_path(unit_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise DomainError("DUPLICATE_REQUEST", f"unit {unit_id} already has a signing key")
    pem = private_key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8,
                                    BestAvailableEncryption(password.encode("utf-8")))
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(pem)
    try:
        os.chmod(tmp, 0o600)
    except OSError:  # Windows ignores POSIX modes
        pass
    tmp.replace(path)
    return path


def generate_key(unit_id: str, password: str) -> Ed25519PrivateKey:
    key = Ed25519PrivateKey.generate()
    store_key(unit_id, key, password)
    return key


def load_key(unit_id: str, password: str) -> Ed25519PrivateKey:
    """Unlock the unit key. SIGNING_KEY_MISSING if there is none or it cannot be unlocked."""
    path = key_path(unit_id)
    if not path.exists():
        raise DomainError("SIGNING_KEY_MISSING",
                          "this unit has no signing key yet: create it in setup (POST /signoff/key)")
    try:
        key = load_pem_private_key(path.read_bytes(), password=password.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise DomainError("SIGNING_KEY_MISSING",
                          "the signing key cannot be unlocked with this password: it belongs to "
                          "the owner who created it") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise DomainError("SIGNING_KEY_MISSING", "the stored key is not an Ed25519 key")
    return key


# ---- signing ------------------------------------------------------------------------------

def sign_bytes(private_key: Ed25519PrivateKey, message: bytes) -> str:
    return private_key.sign(message).hex()


def sign_covers(
    private_key: Ed25519PrivateKey, covers: SignatureCovers, signed_at: str
) -> Signature:
    """Sign canonical(covers) and return the Signature record shipped in the bundle."""
    covers_dict = covers.model_dump(mode="json")
    pub = public_key_raw(private_key)
    return Signature(
        public_key=pub.hex(),
        fingerprint=fingerprint(pub),
        value=sign_bytes(private_key, covers_message(covers_dict)),
        covers=covers,
        signed_at=signed_at,
    )
