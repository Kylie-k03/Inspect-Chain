"""DomainError: the one exception services raise. The app maps it to HTTP (contract 3.5).

Owner: P2. Adding a code is a contract change: add a line to the contract log in CONTEXT.md.
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    # Codes listed in contract section 3.5
    NO_MODEL = "NO_MODEL"
    GATE_FAILED = "GATE_FAILED"
    GLARE_LOCK = "GLARE_LOCK"
    BATCH_LOCKED = "BATCH_LOCKED"
    PENDING_SCANS = "PENDING_SCANS"
    RULESET_MISSING = "RULESET_MISSING"
    DUPLICATE_REQUEST = "DUPLICATE_REQUEST"
    VERIFY_FAILED = "VERIFY_FAILED"
    BAD_TRANSITION = "BAD_TRANSITION"
    TOO_FEW_SAMPLES = "TOO_FEW_SAMPLES"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
    # Codes used in the task pseudocode but missing from 3.5 (contract log entry C-003)
    EMPTY_BATCH = "EMPTY_BATCH"
    BAD_SHAPE = "BAD_SHAPE"
    BAD_SCORE = "BAD_SCORE"
    NOT_APPROVED = "NOT_APPROVED"
    # A referenced row does not exist, or belongs to another unit (never 403). C-022
    NOT_FOUND = "NOT_FOUND"
    # Auth (C-023): same error shape as every other failure
    UNAUTHENTICATED = "UNAUTHENTICATED"  # no, bad, expired or revoked token / bad credentials
    FORBIDDEN = "FORBIDDEN"  # authenticated, wrong role
    TOO_MANY_ATTEMPTS = "TOO_MANY_ATTEMPTS"  # login lockout
    # Sign-off (C-038)
    REAUTH_FAILED = "REAUTH_FAILED"  # password re-entry at signing did not match
    SIGNING_KEY_MISSING = "SIGNING_KEY_MISSING"  # no unit key yet, or it cannot be unlocked
    # Raised by the stub switch when an implementation has not shipped yet
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
    # Factory accounts (C-059): one-time codes and their delivery
    OTP_INVALID = "OTP_INVALID"  # wrong code (attempts left in details)
    OTP_EXPIRED = "OTP_EXPIRED"  # code or sign-up expired, or already used: request a new one
    OTP_DELIVERY_FAILED = "OTP_DELIVERY_FAILED"  # email/SMS provider not set up or failed


HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.NO_MODEL: 503,
    ErrorCode.GATE_FAILED: 422,
    ErrorCode.GLARE_LOCK: 422,
    ErrorCode.BATCH_LOCKED: 409,
    ErrorCode.PENDING_SCANS: 409,
    ErrorCode.RULESET_MISSING: 409,
    ErrorCode.DUPLICATE_REQUEST: 409,
    ErrorCode.VERIFY_FAILED: 422,
    ErrorCode.BAD_TRANSITION: 409,
    ErrorCode.TOO_FEW_SAMPLES: 422,
    ErrorCode.LLM_UNAVAILABLE: 503,
    ErrorCode.EMPTY_BATCH: 422,
    ErrorCode.BAD_SHAPE: 422,
    ErrorCode.BAD_SCORE: 422,
    ErrorCode.NOT_APPROVED: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.TOO_MANY_ATTEMPTS: 429,
    ErrorCode.REAUTH_FAILED: 403,
    ErrorCode.SIGNING_KEY_MISSING: 409,
    ErrorCode.NOT_IMPLEMENTED: 501,
    ErrorCode.OTP_INVALID: 422,
    ErrorCode.OTP_EXPIRED: 422,
    ErrorCode.OTP_DELIVERY_FAILED: 503,
}


class DomainError(Exception):
    """Raised by services. Example: raise DomainError("BATCH_LOCKED", "batch B-014 is signed")."""

    def __init__(
        self,
        code: ErrorCode | str,
        message: str | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.code = ErrorCode(code)
        self.message = message or self.code.value
        self.details = details
        self.headers = headers  # e.g. WWW-Authenticate, Retry-After
        super().__init__(f"{self.code.value}: {self.message}")

    @property
    def http_status(self) -> int:
        return HTTP_STATUS[self.code]

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code.value, "message": self.message, "details": self.details}
