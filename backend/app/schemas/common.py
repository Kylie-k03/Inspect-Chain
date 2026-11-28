"""Constrained types shared by every contract. Owner: P2.

Contract rule 3.1: no floats in hashed data. Scores and percentages are strings with
exactly six decimals ("0.312500"). Integers stay within +/-(2^53 - 1). Timestamps are ISO 8601 UTC
with milliseconds and a trailing Z.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

SIX_DEC_PATTERN = r"^\d+\.\d{6}$"
SixDec = Annotated[str, StringConstraints(pattern=SIX_DEC_PATTERN)]
"""Non-negative decimal with exactly six places, e.g. "0.312500"."""

Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
"""Lower-case hex SHA-256."""

UtcTimestamp = Annotated[
    str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
]
"""e.g. "2026-11-26T09:14:03.120Z"."""

SafeInt = Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]  # JS safe integers (C-019)

AiVerdict = Literal["pass", "unsure", "fail"]
FinalVerdict = Literal["pass", "fail"]
CheckResult = Literal["pass", "fail"]
RuleAction = Literal["reject", "flag", "accept"]
ThresholdStatus = Literal["provisional", "confirmed"]

GENESIS_HASH = "0" * 64

_SIX = Decimal("0.000001")


def fmt6(value: Decimal | int | str) -> str:
    """Format a number as a six-decimal string. Floats are refused on purpose."""
    if isinstance(value, float):
        raise TypeError("fmt6() does not accept floats: convert with Decimal(str(x)) knowingly")
    d = Decimal(value).quantize(_SIX, rounding=ROUND_HALF_EVEN)
    if d.is_nan() or d.is_infinite():
        raise ValueError("NaN or Infinity cannot be formatted")
    return f"{d:.6f}"


def utc_now_ms() -> str:
    """Server time as an ISO 8601 UTC string with milliseconds and a trailing Z."""
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
