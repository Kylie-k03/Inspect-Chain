"""Factory accounts: registration, two-factor login, password recovery (C-059). Owner: P2.

Registration
  register()          validate, refuse a username / email / mobile that an ACTIVE account uses,
                      store a pending sign-up (Argon2 password hash), send one code by email and
                      one by SMS. Nothing exists in units/users yet.
  verify_contact()    one code per channel; when both are confirmed the factory is created in
                      one write transaction: a new unit "UNIT-nnn" (the factory ID), its profile,
                      the owner user and the account row.
Login (accounts with a verified email/mobile ALWAYS get a code, whichever login form)
  start_login()       password checked (lockout per identifier and per address), code sent
  finish_login()      code checked -> session token (REMEMBER_ME_DAYS when asked)
Recovery
  forgot()            same answer whether or not the account exists (no enumeration)
  grant_reset()       code checked -> 10-minute single-use reset token
  reset()             strong new password; token_version + 1 ends every existing session

The factory (unit_id) of a session always comes from the user row in the database, never from
the request: tokens carry it only so a mismatch can be refused (deps.current_principal).
"""

from __future__ import annotations

import re
import secrets

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ...config import get_settings
from ...core.errors import DomainError
from ...core.rbac import Principal
from ...core.security import (
    ACCOUNT_LOGIN_UNIT,
    check_lockout,
    check_rate,
    create_reset_token,
    create_session_token,
    decode_reset_token,
    hash_secret,
    now,
    record_attempt,
    record_event,
    unauthenticated,
    validate_strong_password,
    verify_secret,
)
from ...db.models_core import (
    FactoryProfile,
    LoginAttempt,
    OtpChallenge,
    PendingRegistration,
    RevokedToken,
    Unit,
    User,
    UserAccount,
)
from ...db.session import SessionLocal, WriteSession
from ...schemas.auth import (
    FactoryInfo,
    LoginResponse,
    OtpChallengeOut,
    RegisterRequest,
    RegisterResponse,
    RegistrationStatus,
    ResetGrant,
)
from ...schemas.common import utc_now_ms
from . import delivery, otp

USERNAME = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{1,30})[a-z0-9]$")
EMAIL = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
MOBILE = re.compile(r"^\+[1-9]\d{7,14}$")
FACTORY_PREFIX = "UNIT-"
REGISTRATIONS_PER_ADDRESS_HOUR = 10
RECOVERIES_PER_HOUR = 5


def _bad(field: str, message: str) -> DomainError:
    return DomainError("BAD_SHAPE", message, {"field": field})


def normalise_mobile(raw: str) -> str:
    m = re.sub(r"[\s().-]", "", raw)
    if m.startswith("00"):
        m = "+" + m[2:]
    if not MOBILE.match(m):
        raise _bad("mobile", "enter the mobile number with its country code, e.g. +91 98765 43210")
    return m


def normalise(body: RegisterRequest) -> dict:
    username = body.username.lower()
    if not USERNAME.match(username):
        raise _bad("username", "username: 3-32 letters, digits, '.', '_' or '-', starting and ending with a letter or digit")
    email = body.email.lower()
    if not EMAIL.match(email):
        raise _bad("email", "enter a valid email address")
    mobile = normalise_mobile(body.mobile)
    if body.password != body.confirm_password:
        raise _bad("confirm_password", "the two passwords do not match")
    validate_strong_password(body.password, avoid=(username, email.split("@")[0]))
    return {"username": username, "email": email, "mobile": mobile}


def _taken(s, username: str, email: str, mobile: str) -> None:
    """Refuse values an active account already uses (field named, so the form can point at it)."""
    for field, col, value in (("username", UserAccount.username, username), ("email", UserAccount.email, email),
                              ("mobile", UserAccount.mobile, mobile)):
        if s.scalar(select(func.count()).select_from(UserAccount).where(col == value)):
            raise DomainError("DUPLICATE_REQUEST", f"this {field} is already registered", {"field": field})


def _challenge_out(ch: OtpChallenge, dev: bool, other: str | None = None) -> OtpChallengeOut:
    return OtpChallengeOut(challenge_id=ch.challenge_id, purpose=ch.purpose, channel=ch.channel,
                           destination=otp.mask(ch.channel, ch.destination), expires_at=ch.expires_at,
                           resend_after=otp.resend_after(ch), other_channel=other, dev_delivery=dev)


# ---- registration -------------------------------------------------------------------------------

def register(body: RegisterRequest, ip: str) -> RegisterResponse:
    v = normalise(body)
    delivery.ensure_available("email")
    delivery.ensure_available("sms")
    st = get_settings()
    rid = "REG-" + secrets.token_hex(12)
    with WriteSession.begin() as s:
        check_rate(s, "register", ip, REGISTRATIONS_PER_ADDRESS_HOUR, 3600)
        record_event(s, "register", ip)
        _taken(s, v["username"], v["email"], v["mobile"])
        # an unverified sign-up holds no claim: a newer one with the same values replaces it
        for old in s.scalars(select(PendingRegistration).where(
                PendingRegistration.unit_id.is_(None),
                or_(PendingRegistration.username == v["username"], PendingRegistration.email == v["email"],
                    PendingRegistration.mobile == v["mobile"]))):
            s.delete(old)
        s.add(PendingRegistration(
            registration_id=rid, factory_name=body.factory_name, full_name=body.owner_full_name,
            username=v["username"], email=v["email"], mobile=v["mobile"],
            password_hash=hash_secret(body.password), address=body.address, category=body.category,
            created_at=utc_now_ms(), expires_at=now() + st.REGISTRATION_TTL_MINUTES * 60))
        e = otp.issue(s, "register_email", "email", v["email"], rid)
        m = otp.issue(s, "register_mobile", "sms", v["mobile"], rid)
        expires = now() + st.REGISTRATION_TTL_MINUTES * 60
    dev_e = delivery.send_code("email", v["email"], e.code, "register_email")
    dev_m = delivery.send_code("sms", v["mobile"], m.code, "register_mobile")
    return RegisterResponse(registration_id=rid, expires_at=expires,
                            email=_challenge_out(e.challenge, dev_e), mobile=_challenge_out(m.challenge, dev_m))


def _status(reg: PendingRegistration) -> RegistrationStatus:
    return RegistrationStatus(registration_id=reg.registration_id, email_verified=reg.email_verified_at is not None,
                              mobile_verified=reg.mobile_verified_at is not None, activated=reg.unit_id is not None,
                              factory_id=reg.unit_id, factory_name=reg.factory_name, username=reg.username)


def _next_factory_id(s) -> str:
    ids = s.scalars(select(Unit.unit_id).where(Unit.unit_id.like(f"{FACTORY_PREFIX}%")))
    n = max((int(i[len(FACTORY_PREFIX):]) for i in ids if i[len(FACTORY_PREFIX):].isdigit()), default=0)
    return f"{FACTORY_PREFIX}{n + 1:03d}"


def _activate(s, reg: PendingRegistration) -> None:
    """Create the factory: unit + profile + owner + account, in the caller's write transaction."""
    _taken(s, reg.username, reg.email, reg.mobile)  # someone may have finished first
    unit_id = _next_factory_id(s)
    stamp = utc_now_ms()
    s.add(Unit(unit_id=unit_id, name=reg.factory_name, created_at=stamp))
    s.flush()
    s.add(FactoryProfile(unit_id=unit_id, address=reg.address, category=reg.category, created_at=stamp))
    user_id = f"{unit_id.lower()}-owner"
    s.add(User(user_id=user_id, unit_id=unit_id, role="owner", name=reg.username,
               secret_hash=reg.password_hash, active=True, created_at=stamp))
    s.flush()
    s.add(UserAccount(user_id=user_id, unit_id=unit_id, username=reg.username, email=reg.email,
                      mobile=reg.mobile, full_name=reg.full_name, email_verified_at=reg.email_verified_at,
                      mobile_verified_at=reg.mobile_verified_at, token_version=0, password_changed_at=None))
    reg.unit_id = unit_id


def verify_contact(registration_id: str, code: str, which: str) -> RegistrationStatus:
    purpose = "register_email" if which == "email" else "register_mobile"
    error: DomainError | None = None
    with WriteSession.begin() as s:
        reg = s.get(PendingRegistration, registration_id)
        if reg is None or (reg.unit_id is None and reg.expires_at <= now()):
            raise DomainError("OTP_EXPIRED", "this sign-up expired or was not found: register again")
        if reg.unit_id is not None:
            return _status(reg)
        done = reg.email_verified_at if which == "email" else reg.mobile_verified_at
        if done is None:
            ch = s.scalar(select(OtpChallenge).where(OtpChallenge.subject_id == registration_id,
                                                     OtpChallenge.purpose == purpose)
                          .order_by(OtpChallenge.created_at.desc()))
            try:
                otp.check(ch, code, (purpose,))
            except DomainError as exc:
                error = exc  # keep the attempt count: commit, then raise
            else:
                if which == "email":
                    reg.email_verified_at = utc_now_ms()
                else:
                    reg.mobile_verified_at = utc_now_ms()
        if error is None and reg.email_verified_at and reg.mobile_verified_at and reg.unit_id is None:
            try:
                with s.begin_nested():
                    _activate(s, reg)
            except IntegrityError as exc:
                raise DomainError("DUPLICATE_REQUEST", "this username, email or mobile was registered meanwhile") from exc
        out = _status(reg)
    if error is not None:
        raise error
    return out


def challenge_purpose(challenge_id: str) -> str | None:
    with SessionLocal() as s:
        ch = s.get(OtpChallenge, challenge_id)
        return ch.purpose if ch is not None else None


# ---- login --------------------------------------------------------------------------------------

def _account_for(s, identifier: str) -> UserAccount | None:
    ident = identifier.strip().lower()
    return s.scalar(select(UserAccount).where(or_(UserAccount.username == ident, UserAccount.email == ident)))


def _session(user: User, account: UserAccount | None, remember_me: bool) -> LoginResponse:
    token, exp = create_session_token(user.user_id, user.unit_id, user.role,
                                      version=account.token_version if account else 0, remember_me=remember_me)
    return LoginResponse(access_token=token, expires_at=exp, role=user.role, unit_id=user.unit_id,
                         user_id=user.user_id, name=user.name)


def _send_login_code(user: User, account: UserAccount, channel: str, remember_me: bool) -> OtpChallengeOut:
    dest = account.email if channel == "email" else account.mobile
    other = "sms" if channel == "email" else "email"
    with WriteSession.begin() as s:
        issued = otp.issue(s, "login", channel, dest, user.user_id, remember_me=remember_me)
    dev = delivery.send_code(channel, dest, issued.code, "login")
    return _challenge_out(issued.challenge, dev, other)


def login_with_account(identifier: str, password: str, ip: str, remember_me: bool,
                       channel: str) -> OtpChallengeOut:
    with SessionLocal() as s:
        account = _account_for(s, identifier)
        # one lockout counter per account, whether the username or the email was typed
        key = account.username if account else identifier.strip().lower()[:100]
        check_lockout(s, ACCOUNT_LOGIN_UNIT, key, ip)
        user = s.get(User, account.user_id) if account else None
        usable = user is not None and user.active
        ok = verify_secret(user.secret_hash if usable else None, password)
        record_attempt(s, ACCOUNT_LOGIN_UNIT, key, ip, success=ok)
    if not ok:
        raise unauthenticated("invalid username, email or password")  # same message for every case
    delivery.ensure_available(channel)
    return _send_login_code(user, account, channel, remember_me)


def login_with_unit(user: User, remember_me: bool, channel: str) -> LoginResponse | OtpChallengeOut:
    """The unit + name form, after its own password check. A registered account still needs
    its code: the unit form must not be a way around the second factor."""
    with SessionLocal() as s:
        account = s.get(UserAccount, user.user_id)
    if account is None:
        return _session(user, None, remember_me=False)
    delivery.ensure_available(channel)
    return _send_login_code(user, account, channel, remember_me)


def finish_login(challenge_id: str, code: str, ip: str) -> LoginResponse:
    error: DomainError | None = None
    with WriteSession.begin() as s:
        ch = s.get(OtpChallenge, challenge_id)
        account = s.get(UserAccount, ch.subject_id) if ch is not None and ch.subject_id else None
        if account is not None:
            check_lockout(s, ACCOUNT_LOGIN_UNIT, account.username, ip)
        try:
            otp.check(ch, code, ("login",))
        except DomainError as exc:
            error = exc
            if account is not None and exc.code.value in ("OTP_INVALID", "TOO_MANY_ATTEMPTS"):
                # a wrong code counts like a wrong password towards the account's lockout
                s.add(LoginAttempt(unit_id=ACCOUNT_LOGIN_UNIT, name=account.username, ip=ip, at=now(),
                                   success=False))
        else:
            user = s.get(User, ch.subject_id)
            if user is None or not user.active:
                error = unauthenticated("this account is disabled")
            else:
                out = _session(user, account, ch.remember_me)
    if error is not None:
        raise error
    return out


def resend(challenge_id: str, channel: str | None) -> OtpChallengeOut:
    with WriteSession.begin() as s:
        ch = s.get(OtpChallenge, challenge_id)
        if ch is None:
            raise DomainError("OTP_EXPIRED", "this code request was not found: start again")
        other = None
        if ch.purpose == "login" and ch.subject_id:
            account = s.get(UserAccount, ch.subject_id)
            if account is None:
                raise DomainError("OTP_EXPIRED", "this code request was not found: start again")
            target = channel or ch.channel
            dest = account.email if target == "email" else account.mobile
            other = "sms" if target == "email" else "email"
            if target != ch.channel:
                delivery.ensure_available(target)
            code = otp.reissue(s, ch, target, dest)
        else:
            if channel is not None and channel != ch.channel:
                raise _bad("channel", "this code can only be sent to the same address or number")
            if ch.purpose.startswith("register_"):
                reg = s.get(PendingRegistration, ch.subject_id)
                if reg is None or reg.unit_id is not None or reg.expires_at <= now():
                    raise DomainError("OTP_EXPIRED", "this sign-up expired or is finished: register again")
            code = otp.reissue(s, ch)
        dest, purpose, ch_channel, subject = ch.destination, ch.purpose, ch.channel, ch.subject_id
        shown = otp.mask(ch.channel, ch.destination) if purpose != "reset" else _reset_destination(ch.channel)
        snapshot = OtpChallengeOut(challenge_id=ch.challenge_id, purpose=ch.purpose, channel=ch.channel,
                                   destination=shown, expires_at=ch.expires_at,
                                   resend_after=otp.resend_after(ch), other_channel=other)
    if subject is not None:
        dev = delivery.send_code(ch_channel, dest, code, purpose)
    else:  # a recovery request for an unknown account: nothing is sent, the answer looks the same
        dev = delivery.provider_for(ch_channel) is None and delivery.dev_fallback_allowed()
    return snapshot.model_copy(update={"dev_delivery": dev})


# ---- password recovery --------------------------------------------------------------------------

def _reset_destination(channel: str) -> str:
    return "your registered " + ("email" if channel == "email" else "mobile number")


def forgot(identifier: str, channel: str, ip: str) -> OtpChallengeOut:
    """Always the same answer, so it never tells whether an account exists: an unknown
    identifier gets a challenge that can never succeed, and nothing is sent."""
    delivery.ensure_available(channel)
    key = identifier.strip().lower()[:100]
    with WriteSession.begin() as s:
        check_rate(s, "forgot_ip", ip, RECOVERIES_PER_HOUR * 4, 3600)
        check_rate(s, "forgot", key, RECOVERIES_PER_HOUR, 3600)
        record_event(s, "forgot_ip", ip)
        record_event(s, "forgot", key)
        account = _account_for(s, identifier)
        user = s.get(User, account.user_id) if account else None
        if account is not None and user is not None and user.active:
            dest = account.email if channel == "email" else account.mobile
            issued = otp.issue(s, "reset", channel, dest, user.user_id)
        else:
            issued = otp.issue(s, "reset", channel, "unknown@account" if channel == "email" else "+0", None)
        code, subject, dest = issued.code, issued.challenge.subject_id, issued.challenge.destination
        out = _challenge_out(issued.challenge, False).model_copy(update={"destination": _reset_destination(channel)})
    if subject is not None:
        dev = delivery.send_code(channel, dest, code, "reset")
    else:
        dev = delivery.provider_for(channel) is None and delivery.dev_fallback_allowed()
    return out.model_copy(update={"dev_delivery": dev})


def grant_reset(challenge_id: str, code: str) -> ResetGrant:
    """The reset code was right: a 10-minute token that allows ONE password change."""
    error: DomainError | None = None
    with WriteSession.begin() as s:
        ch = s.get(OtpChallenge, challenge_id)
        try:
            otp.check(ch, code, ("reset",))
            grant = ResetGrant(reset_token=create_reset_token(ch.challenge_id, ch.subject_id),
                               expires_at=now() + 600)
        except DomainError as exc:
            error = exc
    if error is not None:
        raise error
    return grant


def reset(reset_token: str, new_password: str, confirm_password: str) -> None:
    claims = decode_reset_token(reset_token)
    if new_password != confirm_password:
        raise _bad("confirm_password", "the two passwords do not match")
    with WriteSession.begin() as s:
        ch = s.get(OtpChallenge, claims["jti"])
        used = s.get(RevokedToken, claims["jti"]) is not None
        if ch is None or ch.purpose != "reset" or ch.consumed_at is None or used or ch.subject_id != claims["sub"]:
            raise DomainError("OTP_EXPIRED", "this reset was already used or is not valid: start again")
        user = s.get(User, claims["sub"])
        account = s.get(UserAccount, claims["sub"])
        if user is None or account is None or not user.active:
            raise DomainError("OTP_EXPIRED", "this account cannot be reset: start again")
        validate_strong_password(new_password, avoid=(account.username, account.email.split("@")[0]))
        if verify_secret(user.secret_hash, new_password):
            raise _bad("new_password", "choose a password different from the current one")
        user.secret_hash = hash_secret(new_password)
        account.token_version += 1  # every existing session ends
        account.password_changed_at = utc_now_ms()
        s.add(RevokedToken(jti=claims["jti"], expires_at=claims["exp"]))  # the reset token is spent


# ---- session and profile ------------------------------------------------------------------------

def logout(who: Principal) -> None:
    if who.user_id is None or who.jti is None:
        return  # buyer links are withdrawn by the owner, not by the holder
    with WriteSession.begin() as s:
        if s.get(RevokedToken, who.jti) is None:
            s.add(RevokedToken(jti=who.jti, expires_at=who.exp or now() + 86400))
        for old in s.scalars(select(RevokedToken).where(RevokedToken.expires_at < now())):
            s.delete(old)  # housekeeping: expired tokens are refused anyway


def factory_info(who: Principal) -> FactoryInfo | None:
    if who.user_id is None:
        return None
    with SessionLocal() as s:
        unit = s.get(Unit, who.unit_id)
        if unit is None:
            return None
        profile = s.get(FactoryProfile, who.unit_id)
        owner_account = s.scalar(select(UserAccount).join(User, User.user_id == UserAccount.user_id)
                                 .where(UserAccount.unit_id == who.unit_id, User.role == "owner"))
        is_owner = who.role.value == "owner"
        return FactoryInfo(
            factory_id=unit.unit_id, factory_name=unit.name,
            category=profile.category if profile else None, address=profile.address if profile else None,
            owner_name=owner_account.full_name if owner_account else None,
            username=owner_account.username if owner_account and is_owner else None,
            email=owner_account.email if owner_account and is_owner else None,
            mobile=owner_account.mobile if owner_account and is_owner else None)
