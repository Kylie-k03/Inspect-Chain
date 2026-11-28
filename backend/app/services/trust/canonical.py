"""Canonical JSON: the exact bytes that get hashed and signed. Owner: P2.

Python here and JavaScript in verifier/canonical.js must produce identical bytes for the same
value. tests/p2/golden_vectors.json pins that down; both languages run it.

Rules (contract 3.1):
  * UTF-8, keys sorted, separators "," and ":" with no spaces, non-ASCII written as-is
  * allowed types: dict (ASCII string keys), list, str, int (|n| <= 2^53 - 1), bool, None.
    2^53 itself is refused: after JSON.parse, JavaScript cannot tell 2^53 from 2^53 + 1 (C-019)
  * floats are refused, never rounded: scores are six-decimal strings
  * strings must be NFC and contain no lone surrogates
  * keys must be ASCII, because Python sorts by code point and JavaScript by UTF-16 unit,
    and those orders differ for characters outside the BMP

Anything else (float, Decimal, datetime, tuple, set, bytes) raises CanonicalError.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from typing import Any

MAX_SAFE_INT = 2**53 - 1  # JavaScript Number.MAX_SAFE_INTEGER


class CanonicalError(ValueError):
    """The value cannot be hashed. `path` says where, e.g. records[3].detector_score."""

    def __init__(self, message: str, path: str) -> None:
        self.path = path or "<root>"
        super().__init__(f"{self.path}: {message}")


def _check(o: Any, path: str) -> None:
    # bool before int: bool is a subclass of int in Python
    if o is None or isinstance(o, bool):
        return
    if isinstance(o, int):
        if abs(o) > MAX_SAFE_INT:
            raise CanonicalError("integer beyond 2^53 - 1 (JavaScript loses precision)", path)
        return
    if isinstance(o, float):
        raise CanonicalError("float in hashed data: use a six-decimal string", path)
    if isinstance(o, str):
        _check_str(o, path)
        return
    if isinstance(o, dict):
        for k, v in o.items():
            if not isinstance(k, str):
                raise CanonicalError(f"non-string key {k!r}", path)
            if not k.isascii():
                raise CanonicalError(f"non-ASCII key {k!r}", path)
            _check(v, f"{path}.{k}" if path else k)
        return
    if isinstance(o, list):
        for i, v in enumerate(o):
            _check(v, f"{path}[{i}]")
        return
    raise CanonicalError(f"type {type(o).__name__} is not allowed in hashed data", path)


def _check_str(s: str, path: str) -> None:
    for ch in s:
        if 0xD800 <= ord(ch) <= 0xDFFF:
            raise CanonicalError("lone surrogate in string", path)
    if unicodedata.normalize("NFC", s) != s:
        raise CanonicalError("string is not in Unicode NFC form", path)


def check(obj: Any) -> None:
    """Raise CanonicalError if `obj` cannot be hashed."""
    _check(obj, "")


def canonical(obj: Any) -> bytes:
    """Canonical UTF-8 bytes of a JSON-compatible value."""
    _check(obj, "")
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_sha256(obj: Any) -> str:
    """sha256 hex of canonical(obj). Use this for record hashes, rule-set and manifest hashes."""
    return sha256_hex(canonical(obj))
