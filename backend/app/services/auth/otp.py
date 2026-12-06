"""One-time codes (C-059). Owner: P2.

  * 6 random digits (secrets), stored only as HMAC-SHA256(JWT_SECRET, challenge_id:code)
  * valid OTP_TTL_SECONDS; OTP_MAX_ATTEMPTS wrong entries end the challenge (start again)
  * "send again" after OTP_RESEND_SECONDS, at most OTP_MAX_SENDS per challenge, and at most
    SENDS_PER_DESTINATION_HOUR codes to one address or number per hour, whatever the challenge;
    a new send replaces the code (the old one stops working), wrong attempts keep counting
  * a challenge is consumed by its first correct code
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.errors import DomainError
from ...core.security import check_rate, now, record_event
from ...db.models_core import OtpChallenge

CODE_DIGITS = 6
SENDS_PER_DESTINATION_HOUR = 10


@dataclass
class Issued:
    challenge: OtpChallenge
    code: str


def new_code() -> str:
    return f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"


def code_hash(challenge_id: str, code: str) -> str:
    key = get_settings().JWT_SECRET.encode()
    return hmac.new(key, f"{challenge_id}:{code}".encode(), hashlib.sha256).hexdigest()


def mask(channel: str, destination: str) -> str:
    """What the screen shows: s****a@example.com, +91 ••••••3210."""
    if channel == "email":
        name, _, domain = destination.partition("@")
        shown = name[0] + "•" * max(1, len(name) - 2) + (name[-1] if len(name) > 1 else "")
        return f"{shown}@{domain}"
    return destination[:3] + " " + "•" * max(0, len(destination) - 7) + destination[-4:]


def _limit_destination(s: Session, destination: str) -> None:
    check_rate(s, "otp_send", destination, SENDS_PER_DESTINATION_HOUR, 3600)
    record_event(s, "otp_send", destination)


def issue(s: Session, purpose: str, channel: str, destination: str, subject_id: str | None,
          remember_me: bool = False) -> Issued:
    """A new challenge with a fresh code (the caller sends the code after commit)."""
    if subject_id is not None:
        _limit_destination(s, destination)
    t = now()
    cid = secrets.token_hex(16)
    code = new_code()
    ch = OtpChallenge(challenge_id=cid, purpose=purpose, channel=channel, destination=destination,
                      subject_id=subject_id, code_hash=code_hash(cid, code),
                      expires_at=t + get_settings().OTP_TTL_SECONDS, attempts=0, sends=1,
                      last_sent_at=t, remember_me=remember_me, consumed_at=None, created_at=t)
    s.add(ch)
    return Issued(ch, code)


def resend_after(ch: OtpChallenge) -> int:
    return ch.last_sent_at + get_settings().OTP_RESEND_SECONDS


def reissue(s: Session, ch: OtpChallenge, channel: str | None = None, destination: str | None = None) -> str:
    """"Send again" (optionally on the other channel): new code, same challenge."""
    st = get_settings()
    if ch.consumed_at is not None or ch.attempts >= st.OTP_MAX_ATTEMPTS:
        raise DomainError("OTP_EXPIRED", "this code request is finished: start again")
    wait = resend_after(ch) - now()
    if wait > 0:
        raise DomainError("TOO_MANY_ATTEMPTS", f"You can ask for a new code in {wait} seconds.",
                          {"retry_after_s": wait}, headers={"Retry-After": str(wait)})
    if ch.sends >= st.OTP_MAX_SENDS:
        raise DomainError("TOO_MANY_ATTEMPTS", "No more codes for this request: start again.",
                          {"retry_after_s": None})
    if channel is not None:
        ch.channel, ch.destination = channel, destination
    if ch.subject_id is not None:
        _limit_destination(s, ch.destination)
    code = new_code()
    t = now()
    ch.code_hash, ch.sends, ch.last_sent_at, ch.expires_at = code_hash(ch.challenge_id, code), ch.sends + 1, t, t + st.OTP_TTL_SECONDS
    return code


def check(ch: OtpChallenge | None, code: str, purposes: tuple[str, ...]) -> OtpChallenge:
    """Validate a code against its challenge. Counts a wrong attempt on the row (the caller
    commits either way). Raises OTP_EXPIRED / OTP_INVALID / TOO_MANY_ATTEMPTS."""
    st = get_settings()
    if ch is None or ch.purpose not in purposes:
        raise DomainError("OTP_EXPIRED", "this code request was not found: start again")
    if ch.consumed_at is not None:
        raise DomainError("OTP_EXPIRED", "this code was already used: start again")
    if ch.attempts >= st.OTP_MAX_ATTEMPTS:
        raise DomainError("TOO_MANY_ATTEMPTS", "Too many wrong codes: start again.", {"retry_after_s": None})
    if ch.expires_at <= now():
        raise DomainError("OTP_EXPIRED", "this code expired: ask for a new one")
    ok = (code.isascii() and code.isdigit() and len(code) == CODE_DIGITS and ch.subject_id is not None
          and hmac.compare_digest(ch.code_hash, code_hash(ch.challenge_id, code)))
    if not ok:
        ch.attempts += 1
        left = st.OTP_MAX_ATTEMPTS - ch.attempts
        if left <= 0:
            raise DomainError("TOO_MANY_ATTEMPTS", "Too many wrong codes: start again.", {"retry_after_s": None})
        raise DomainError("OTP_INVALID", f"that code is not right ({left} attempts left)", {"attempts_left": left})
    ch.consumed_at = now()
    return ch
