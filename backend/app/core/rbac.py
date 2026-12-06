"""Roles, the authenticated principal, and tenancy-scoped queries. Owner: P2. P2 Task 4.

THE RULE: every query on tenant data goes through scoped() or get_or_404(). Never write
session.query(Model) / select(Model) on a tenant table in a router or service.

* Another unit's id answers 404, never 403, so ids never leak (tests/p2/test_tenancy.py).
* A buyer sees only the one batch their link names: scoped() also filters on batch_id, and
  tables without a batch_id are invisible to buyers.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, TypeVar

from sqlalchemy import Select, false, select
from sqlalchemy.orm import Session

from .errors import DomainError

M = TypeVar("M")


class Role(str, Enum):
    OWNER = "owner"
    OPERATOR = "operator"
    BUYER = "buyer"


@dataclass(frozen=True)
class Principal:
    """Who is calling. user_id is None for buyers; batch_id is set only for buyers."""

    role: Role
    unit_id: str
    user_id: str | None = None
    name: str | None = None
    batch_id: str | None = None
    jti: str | None = None
    exp: int | None = None  # session tokens: expiry, so logout can keep the revocation until then

    @property
    def actor_id(self) -> str:
        """Stable id for logs and records: the user id, or buyer:<jti>."""
        return self.user_id or f"buyer:{self.jti}"


def scoped(model: type[M], principal: Principal) -> Select[tuple[M]]:
    """select(model) limited to the caller's unit (and, for buyers, to their batch)."""
    if not hasattr(model, "unit_id"):
        raise TypeError(f"{model.__name__} has no unit_id: it cannot be queried through scoped()")
    stmt = select(model).where(model.unit_id == principal.unit_id)
    if principal.role is Role.BUYER:
        if hasattr(model, "batch_id"):
            stmt = stmt.where(model.batch_id == principal.batch_id)
        else:
            stmt = stmt.where(false())  # unit-wide tables are not visible to buyers
    return stmt


def get_or_404(session: Session, model: type[M], pk: Any, principal: Principal) -> M:
    """Fetch one row by primary key within the caller's scope, or raise NOT_FOUND (404)."""
    pk_col = model.__mapper__.primary_key[0]
    row = session.scalars(scoped(model, principal).where(pk_col == pk)).first()
    if row is None:
        raise DomainError("NOT_FOUND", f"{model.__name__.lower()} {pk} not found")
    return row
