"""FastAPI dependencies shared by all routers. Owner: P2.

Usage in a router (P1, P2, P3):

    from ..deps import DbSession, OwnerP, StaffP, AnyP
    from ..core.rbac import get_or_404, scoped

    @router.get("/batches/{batch_id}")
    def read_batch(batch_id: str, db: DbSession, who: StaffP):
        batch = get_or_404(db, Batch, batch_id, who)   # 404 for another unit's id
        ...

Principals:  OwnerP (owner)  OperatorP (operator)  StaffP (owner or operator)
             BuyerP (buyer magic link)  AnyP (any authenticated caller)
No token, a bad or expired token, a revoked link or a disabled user -> 401.
Wrong role -> 403.
"""

from __future__ import annotations

from typing import Annotated, Callable

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .core.errors import DomainError
from .core.rbac import Principal, Role
from .core.security import decode_token, now, unauthenticated
from .db.models_core import BuyerLink, RevokedToken, User, UserAccount
from .db.session import get_session

DbSession = Annotated[Session, Depends(get_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def _bearer(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise unauthenticated()
    return token.strip()


def current_principal(request: Request, db: DbSession) -> Principal:
    claims = decode_token(_bearer(request))

    if claims["typ"] == "session":
        user = db.get(User, claims.get("sub"))
        # the token's role and unit must still match the user row (no role confusion)
        if (user is None or not user.active or user.role != claims["role"]
                or user.unit_id != claims["unit"] or claims["role"] == "buyer"):
            raise unauthenticated("invalid token")
        if db.get(RevokedToken, claims["jti"]) is not None:
            raise unauthenticated("signed out: log in again")
        account = db.get(UserAccount, user.user_id)
        if account is not None and claims.get("ver", 0) != account.token_version:
            raise unauthenticated("session ended (password changed): log in again")
        return Principal(role=Role(user.role), unit_id=user.unit_id, user_id=user.user_id,
                         name=user.name, jti=claims["jti"], exp=claims["exp"])

    # buyer magic link
    link = db.get(BuyerLink, claims["jti"])
    if (link is None or link.revoked or link.expires_at <= now() or claims["role"] != "buyer"
            or link.unit_id != claims["unit"] or link.batch_id != claims.get("batch")):
        raise unauthenticated("link expired or withdrawn")
    return Principal(role=Role.BUYER, unit_id=link.unit_id, batch_id=link.batch_id, jti=link.jti)


def require_roles(*roles: Role) -> Callable[..., Principal]:
    allowed = frozenset(roles)

    def dependency(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if principal.role not in allowed:
            raise DomainError("FORBIDDEN", "this action is not available for your role",
                              {"role": principal.role.value,
                               "allowed": sorted(r.value for r in allowed)})
        return principal

    return dependency


AnyP = Annotated[Principal, Depends(current_principal)]
OwnerP = Annotated[Principal, Depends(require_roles(Role.OWNER))]
OperatorP = Annotated[Principal, Depends(require_roles(Role.OPERATOR))]
StaffP = Annotated[Principal, Depends(require_roles(Role.OWNER, Role.OPERATOR))]
BuyerP = Annotated[Principal, Depends(require_roles(Role.BUYER))]
