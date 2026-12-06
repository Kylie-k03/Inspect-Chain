"""Secrets, tokens and login lockout. Owner: P2. P2 Task 4.

* Passwords and PINs: Argon2id (argon2-cffi). Unknown users still cost one hash, so response
  time does not reveal which names exist.
* Tokens: JWT HS256 signed with JWT_SECRET. Kinds, told apart by the `typ` claim:
    session  {sub: user_id, unit, role: owner|operator, ver}  from POST /auth/login (+ code)
    buyer    {unit, role: buyer, batch, jti}                  magic link for ONE batch
    reset    {sub: user_id, jti: challenge}                   10 minutes, password reset only
  The role in a session token is re-checked against the database on every request, and a
  buyer token must match an unrevoked BuyerLink row, so a token can never act as another role.
  A session token also stops working after logout (its jti is revoked) or a password reset
  (the account's token_version moves on). A reset token is never accepted as a session.
* Lockout: LOCKOUT_MAX_FAILURES failed logins within LOCKOUT_WINDOW_S, counted per unit+name
  and separately per client address, return TOO_MANY_ATTEMPTS (429) with Retry-After.
"""

from __future__ import annotations

import secrets
import time
import uuid
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.models_core import LoginAttempt
from .errors import DomainError

JWT_ALGORITHM = "HS256"
LOCKOUT_MAX_FAILURES = 5
LOCKOUT_WINDOW_S = 5 * 60
BUYER_LINK_DEFAULT_HOURS = 24 * 14
BUYER_LINK_MAX_HOURS = 24 * 30

# Real runs use argon2-cffi's defaults (deliberately slow). Tests use cheap parameters so the
# suite stays fast; hashes stay valid Argon2id either way.
_hasher = (PasswordHasher(time_cost=1, memory_cost=1024, parallelism=1)
           if get_settings().APP_ENV == "test" else PasswordHasher())
_DUMMY_HASH = _hasher.hash("timing-equaliser-" + secrets.token_hex(8))


_clock = time.time  # tests: monkeypatch security._clock to move time forward


def now() -> int:
    """Epoch seconds, from the replaceable clock."""
    return int(_clock())


# ---- secrets ------------------------------------------------------------------------------

def validate_password(password: str) -> None:
    if len(password) < 8:
        raise DomainError("BAD_SHAPE", "password must be at least 8 characters")


def validate_strong_password(password: str, *, avoid: tuple[str, ...] = ()) -> None:
    """Factory accounts: at least 10 characters, three of lower / upper / digit / symbol, and
    not containing the username or the email name."""
    problems = []
    if len(password) < 10:
        problems.append("at least 10 characters")
    if len(password) > 128:
        problems.append("at most 128 characters")
    classes = sum([any(c.islower() for c in password), any(c.isupper() for c in password),
                   any(c.isdigit() for c in password), any(not c.isalnum() for c in password)])
    if classes < 3:
        problems.append("three of: a lower-case letter, a capital letter, a digit, a symbol")
    low = password.lower()
    if any(a and len(a) >= 3 and a.lower() in low for a in avoid):
        problems.append("not containing your username or email name")
    if problems:
        raise DomainError("BAD_SHAPE", "password needs " + "; ".join(problems), {"field": "password"})


def validate_pin(pin: str) -> None:
    if not (pin.isdigit() and pin.isascii() and 4 <= len(pin) <= 8):
        raise DomainError("BAD_SHAPE", "PIN must be 4 to 8 digits")


def hash_secret(secret: str) -> str:
    return _hasher.hash(secret)


def verify_secret(secret_hash: str | None, secret: str) -> bool:
    """Constant-ish time: always runs one Argon2 verification, even for unknown users."""
    try:
        return _hasher.verify(secret_hash or _DUMMY_HASH, secret) and secret_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# ---- tokens -------------------------------------------------------------------------------

TokenType = Literal["session", "buyer"]


def _encode(claims: dict[str, Any]) -> str:
    return jwt.encode(claims, get_settings().JWT_SECRET, algorithm=JWT_ALGORITHM)


def create_session_token(user_id: str, unit_id: str, role: str, *, version: int = 0,
                         remember_me: bool = False) -> tuple[str, int]:
    """`ver` must equal the account's token_version on every request (a password reset bumps
    it, ending every session). remember_me: REMEMBER_ME_DAYS instead of JWT_EXPIRE_MINUTES."""
    issued = now()
    s = get_settings()
    exp = issued + (s.REMEMBER_ME_DAYS * 86400 if remember_me else s.JWT_EXPIRE_MINUTES * 60)
    token = _encode({"typ": "session", "sub": user_id, "unit": unit_id, "role": role,
                     "ver": version, "iat": issued, "exp": exp, "jti": uuid.uuid4().hex})
    return token, exp


RESET_TOKEN_SECONDS = 10 * 60


def create_reset_token(challenge_id: str, user_id: str) -> str:
    """Proof that the reset code was entered. typ "reset" is refused by decode_token, so it
    can never act as a session; it is single use (the challenge is consumed by the reset)."""
    issued = now()
    return _encode({"typ": "reset", "sub": user_id, "jti": challenge_id, "unit": "-", "role": "-",
                    "iat": issued, "exp": issued + RESET_TOKEN_SECONDS})


def decode_reset_token(token: str) -> dict[str, Any]:
    try:
        claims = jwt.decode(token, get_settings().JWT_SECRET, algorithms=[JWT_ALGORITHM],
                            options={"require": ["exp", "typ", "sub", "jti"], "verify_exp": False,
                                     "verify_iat": False})
    except jwt.PyJWTError as exc:
        raise DomainError("OTP_EXPIRED", "this reset link is not valid: start again") from exc
    if claims["typ"] != "reset" or claims["exp"] <= now():
        raise DomainError("OTP_EXPIRED", "this reset step expired: start again")
    return claims


def create_buyer_token(unit_id: str, batch_id: str, jti: str, exp: int) -> str:
    return _encode({"typ": "buyer", "sub": f"buyer:{jti}", "unit": unit_id, "role": "buyer",
                    "batch": batch_id, "iat": now(), "exp": exp, "jti": jti})


def decode_token(token: str) -> dict[str, Any]:
    """Verify signature and expiry. Raises UNAUTHENTICATED with a neutral message."""
    try:
        claims = jwt.decode(
            token, get_settings().JWT_SECRET, algorithms=[JWT_ALGORITHM],
            # expiry is checked below against now(), so tests can move the clock
            options={"require": ["exp", "iat", "typ", "unit", "role", "jti"],
                     "verify_exp": False, "verify_iat": False},
        )
    except jwt.ExpiredSignatureError as exc:
        raise unauthenticated("token expired") from exc
    except jwt.PyJWTError as exc:
        raise unauthenticated("invalid token") from exc
    if claims["exp"] <= now():
        raise unauthenticated("token expired")
    if claims["typ"] not in ("session", "buyer"):
        raise unauthenticated("invalid token")
    return claims


def unauthenticated(message: str = "authentication required") -> DomainError:
    return DomainError("UNAUTHENTICATED", message, headers={"WWW-Authenticate": "Bearer"})


# ---- lockout ------------------------------------------------------------------------------

def check_lockout(session: Session, unit_id: str, name: str, ip: str) -> None:
    since = now() - LOCKOUT_WINDOW_S
    base = select(func.count(), func.min(LoginAttempt.at)).where(
        LoginAttempt.success.is_(False), LoginAttempt.at > since)
    for cond in ((LoginAttempt.unit_id == unit_id) & (LoginAttempt.name == name),
                 LoginAttempt.ip == ip):
        count, oldest = session.execute(base.where(cond)).one()
        if count >= LOCKOUT_MAX_FAILURES:
            retry = max(1, oldest + LOCKOUT_WINDOW_S - now())
            raise DomainError("TOO_MANY_ATTEMPTS",
                              f"Too many failed attempts. Try again in {retry} seconds.",
                              {"retry_after_s": retry}, headers={"Retry-After": str(retry)})


def record_attempt(session: Session, unit_id: str, name: str, ip: str, success: bool) -> None:
    session.add(LoginAttempt(unit_id=unit_id, name=name, ip=ip, at=now(), success=success))
    session.commit()


# Logins by username / email are counted under this pseudo unit in login_attempts.
ACCOUNT_LOGIN_UNIT = "@account"


# ---- rate limits for unauthenticated actions ----------------------------------------------

def check_rate(session: Session, kind: str, key: str, limit: int, window_s: int) -> None:
    """At most `limit` events of `kind` for `key` within `window_s`, else TOO_MANY_ATTEMPTS."""
    from ..db.models_core import AuthEvent

    since = now() - window_s
    count, oldest = session.execute(
        select(func.count(), func.min(AuthEvent.at)).where(
            AuthEvent.kind == kind, AuthEvent.key == key, AuthEvent.at > since)).one()
    if count >= limit:
        retry = max(1, oldest + window_s - now())
        raise DomainError("TOO_MANY_ATTEMPTS", f"Too many requests. Try again in {retry} seconds.",
                          {"retry_after_s": retry}, headers={"Retry-After": str(retry)})


def record_event(session: Session, kind: str, key: str) -> None:
    from ..db.models_core import AuthEvent

    session.add(AuthEvent(kind=kind, key=key, at=now()))
