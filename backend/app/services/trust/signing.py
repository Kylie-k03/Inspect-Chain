"""Ed25519 signing. Owner: P2.

RESTRICTED IMPORT: in the app only api/signoff.py (via trust.sign_batch) may import this
module. Agents and every other service must not. scripts/seed_demo.py uses it for demo keys.
An import guard test enforces this from Task 8.

Task 2 provides the primitives. Task 8 adds encrypted key storage, password re-entry and
sign_batch() (manifest first, sign, lock, all in one transaction).
"""

from __future__ import annotations

import hashlib

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from ...schemas.bundle import Signature, SignatureCovers
from .keys import covers_message, fingerprint


def demo_private_key(label: str) -> Ed25519PrivateKey:
    """Deterministic key derived from a label. FOR SEEDED DEMO DATA ONLY, never for real batches.

    Ed25519 signatures are deterministic too, so seeded bundles are byte-for-byte reproducible.
    """
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(label.encode("utf-8")).digest())


def public_key_raw(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def sign_covers(
    private_key: Ed25519PrivateKey, covers: SignatureCovers, signed_at: str
) -> Signature:
    """Sign canonical(covers) and return the Signature record shipped in the bundle."""
    covers_dict = covers.model_dump(mode="json")
    pub = public_key_raw(private_key)
    return Signature(
        public_key=pub.hex(),
        fingerprint=fingerprint(pub),
        value=private_key.sign(covers_message(covers_dict)).hex(),
        covers=covers,
        signed_at=signed_at,
    )
