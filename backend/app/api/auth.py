"""Auth routes. Owner: P2. P2 Task 4.

POST /auth/login                        owner (password) or operator (PIN) -> session token
GET  /auth/me                           who am I (any role)
POST /auth/operators                    owner adds an operator to their unit
POST /auth/users/{user_id}/deactivate   owner disables a user of their unit
POST /auth/buyer-links                  owner issues a magic link for ONE signed batch
GET  /auth/buyer-links                  owner lists links of their unit
POST /auth/buyer-links/{jti}/revoke     owner withdraws a link
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from sqlalchemy import select

from ..core.errors import DomainError
from ..core.rbac import get_or_404, scoped
from ..core.security import (
    check_lockout,
    create_buyer_token,
    create_session_token,
    now,
    record_attempt,
    unauthenticated,
    verify_secret,
)
from ..db.models_core import Batch, BuyerLink, User
from ..db.seed import create_user
from ..deps import AnyP, DbSession, OwnerP
from ..schemas.auth import (
    BuyerLinkCreate,
    BuyerLinkOut,
    LoginRequest,
    LoginResponse,
    MeResponse,
    OperatorCreate,
    UserOut,
)
from ..schemas.common import utc_now_ms

router = APIRouter(prefix="/auth", tags=["auth"])

BUYER_LINK_STATUSES = ("signed", "amended")


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, request: Request, db: DbSession) -> LoginResponse:
    ip = _client_ip(request)
    check_lockout(db, body.unit_id, body.name, ip)
    user = db.scalar(select(User).where(User.unit_id == body.unit_id, User.name == body.name))
    usable = user is not None and user.active
    ok = verify_secret(user.secret_hash if usable else None, body.secret)
    record_attempt(db, body.unit_id, body.name, ip, success=ok)
    if not ok:
        raise unauthenticated("invalid unit, name or secret")  # same message for every case
    token, exp = create_session_token(user.user_id, user.unit_id, user.role)
    return LoginResponse(access_token=token, expires_at=exp, role=user.role,
                         unit_id=user.unit_id, user_id=user.user_id, name=user.name)


@router.get("/me", response_model=MeResponse)
def me(who: AnyP) -> MeResponse:
    return MeResponse(role=who.role.value, unit_id=who.unit_id, user_id=who.user_id,
                      name=who.name, batch_id=who.batch_id)


@router.post("/operators", response_model=UserOut, status_code=201)
def add_operator(body: OperatorCreate, db: DbSession, who: OwnerP) -> UserOut:
    user = create_user(db, who.unit_id, "operator", body.name, body.pin)
    db.commit()
    return UserOut(user_id=user.user_id, name=user.name, role=user.role, active=user.active)


@router.post("/users/{user_id}/deactivate", response_model=UserOut)
def deactivate_user(user_id: str, db: DbSession, who: OwnerP) -> UserOut:
    user = get_or_404(db, User, user_id, who)
    if user.user_id == who.user_id:
        raise DomainError("BAD_TRANSITION", "an owner cannot deactivate their own account")
    user.active = False
    db.commit()
    return UserOut(user_id=user.user_id, name=user.name, role=user.role, active=user.active)


@router.post("/buyer-links", response_model=BuyerLinkOut, status_code=201)
def create_buyer_link(body: BuyerLinkCreate, db: DbSession, who: OwnerP) -> BuyerLinkOut:
    batch = get_or_404(db, Batch, body.batch_id, who)
    if batch.status not in BUYER_LINK_STATUSES:
        raise DomainError("BAD_TRANSITION", "buyer links are issued for signed batches only",
                          {"status": batch.status})
    jti = uuid.uuid4().hex
    exp = now() + body.ttl_hours * 3600
    db.add(BuyerLink(jti=jti, unit_id=who.unit_id, batch_id=batch.batch_id,
                     buyer_label=body.buyer_label, created_by=who.user_id,
                     created_at=utc_now_ms(), expires_at=exp, revoked=False))
    db.commit()
    token = create_buyer_token(who.unit_id, batch.batch_id, jti, exp)
    return BuyerLinkOut(jti=jti, batch_id=batch.batch_id, buyer_label=body.buyer_label,
                        expires_at=exp, revoked=False, token=token)


@router.get("/buyer-links", response_model=list[BuyerLinkOut])
def list_buyer_links(db: DbSession, who: OwnerP, batch_id: str | None = None) -> list[BuyerLinkOut]:
    stmt = scoped(BuyerLink, who).order_by(BuyerLink.created_at)
    if batch_id is not None:
        stmt = stmt.where(BuyerLink.batch_id == batch_id)
    return [BuyerLinkOut(jti=l.jti, batch_id=l.batch_id, buyer_label=l.buyer_label,
                         expires_at=l.expires_at, revoked=l.revoked)
            for l in db.scalars(stmt)]


@router.post("/buyer-links/{jti}/revoke", response_model=BuyerLinkOut)
def revoke_buyer_link(jti: str, db: DbSession, who: OwnerP) -> BuyerLinkOut:
    link = get_or_404(db, BuyerLink, jti, who)
    link.revoked = True
    db.commit()
    return BuyerLinkOut(jti=link.jti, batch_id=link.batch_id, buyer_label=link.buyer_label,
                        expires_at=link.expires_at, revoked=True)
