"""Create units and users. Owner: P2.

Bootstrap the first owner (there is no public sign-up):

    python -m backend.app.db.seed --unit U-01 --unit-name "Sharma Packaging" --owner owner --password "change-me-please"

Owners then add operators through POST /auth/operators. Demo users for the seeded unit are
created by scripts/seed_demo.py.
"""

from __future__ import annotations

import argparse
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.errors import DomainError
from ..core.security import hash_secret, validate_password, validate_pin
from ..schemas.common import utc_now_ms
from .base import init_db
from .models_core import Unit, User
from .session import WriteSession, engine


def make_user_id(unit_id: str, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", f"{unit_id}-{name}".lower()).strip("-")
    return slug[:64]


def get_or_create_unit(s: Session, unit_id: str, name: str) -> Unit:
    unit = s.get(Unit, unit_id)
    if unit is None:
        unit = Unit(unit_id=unit_id, name=name, created_at=utc_now_ms())
        s.add(unit)
        s.flush()
    return unit


def create_user(s: Session, unit_id: str, role: str, name: str, secret: str,
                user_id: str | None = None) -> User:
    """Create an owner (password) or operator (PIN). Names are unique within a unit."""
    if role == "owner":
        validate_password(secret)
    elif role == "operator":
        validate_pin(secret)
    else:
        raise DomainError("BAD_SHAPE", f"unknown role {role!r}")
    name = name.strip()
    if not name:
        raise DomainError("BAD_SHAPE", "name is required")
    exists = s.scalar(select(User).where(User.unit_id == unit_id, User.name == name))
    if exists is not None:
        raise DomainError("DUPLICATE_REQUEST", f"a user named {name!r} already exists in this unit")
    user = User(user_id=user_id or make_user_id(unit_id, name), unit_id=unit_id, role=role,
                name=name, secret_hash=hash_secret(secret), active=True,
                created_at=utc_now_ms())
    s.add(user)
    s.flush()
    return user


def get_or_create_user(s: Session, unit_id: str, role: str, name: str, secret: str,
                       user_id: str | None = None) -> User:
    existing = s.scalar(select(User).where(User.unit_id == unit_id, User.name == name))
    return existing or create_user(s, unit_id, role, name, secret, user_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a unit and its first owner.")
    parser.add_argument("--unit", required=True, help="unit id, e.g. U-01")
    parser.add_argument("--unit-name", required=True)
    parser.add_argument("--owner", required=True, help="owner login name")
    parser.add_argument("--password", required=True, help="at least 8 characters")
    args = parser.parse_args()
    init_db(engine)
    with WriteSession.begin() as s:
        get_or_create_unit(s, args.unit, args.unit_name)
        user = create_user(s, args.unit, "owner", args.owner, args.password)
        print(f"created owner {user.name!r} ({user.user_id}) in unit {args.unit}")


if __name__ == "__main__":
    main()
