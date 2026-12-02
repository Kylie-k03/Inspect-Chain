"""Test and seeding helpers for the real trust service. Owner: P2.

Used by tests/contract (the contract_* hooks) and by tests. Not called by the app. Batch
creation with pinned versions arrives in Task 5; until then these helpers create the minimal
unit, product and batch rows directly.
"""

from __future__ import annotations

import json

from sqlalchemy import delete, update

from ...db.base import Base, init_db
from ...config import get_settings
from ...db.models_core import (
    Amendment,
    Batch,
    BuyerLink,
    LimitSample,
    LoginAttempt,
    OutboxMessage,
    Product,
    RuleSetRow,
    Scan,
    SignatureRow,
    SigningKey,
    Unit,
    User,
)
from ...db.session import WriteSession, engine
from ...schemas.common import utc_now_ms
from ...schemas.rule_set import Rule, RuleSet
from .canonical import canonical, canonical_sha256

TEST_UNIT = "U-TEST"
TEST_PRODUCT = "P-TEST"


def ensure_tables() -> None:
    init_db(engine)


def make_open_batch(batch_id: str, unit_id: str = TEST_UNIT, product_id: str = TEST_PRODUCT,
                    size: int = 100, lot_id: str | None = None) -> None:
    """Create (or reopen) a batch with its unit and product. Idempotent."""
    ensure_tables()
    now = utc_now_ms()
    with WriteSession.begin() as s:
        if s.get(Unit, unit_id) is None:
            s.add(Unit(unit_id=unit_id, name=f"Unit {unit_id}", created_at=now))
            s.flush()
        if s.get(Product, product_id) is None:
            s.add(Product(product_id=product_id, unit_id=unit_id, name=f"Product {product_id}",
                          created_at=now))
            s.flush()
        batch = s.get(Batch, batch_id)
        if batch is None:
            s.add(Batch(batch_id=batch_id, unit_id=unit_id, product_id=product_id,
                        lot_id=lot_id or f"LOT-{batch_id}", size=size, status="open",
                        record_count=0, model_version="pm-test", threshold_pass="0.410000",
                        threshold_unsure="0.550000", threshold_status="provisional",
                        created_at=now))
        else:
            batch.status = "open"


def set_batch_status(batch_id: str, status: str) -> None:
    with WriteSession.begin() as s:
        s.get(Batch, batch_id).status = status


def wipe() -> None:
    """Delete every row (P1/P3 tables first, they point at core rows; then core children
    first) and the key files. Tests only."""
    ensure_tables()
    core = (BuyerLink, Amendment, OutboxMessage, SignatureRow, Scan, LoginAttempt,
            SigningKey, User, Batch, RuleSetRow, LimitSample, Product, Unit)
    core_tables = {m.__table__ for m in core}
    with WriteSession.begin() as s:
        for table in reversed(Base.metadata.sorted_tables):
            if table not in core_tables:
                s.execute(table.delete())
        for model in core:
            s.execute(delete(model))
    keys = get_settings().DATA_DIR / "keys"
    if keys.exists():
        for f in keys.glob("*.pem"):
            f.unlink()


DEFAULT_RULES = RuleSet(
    version="v1", provenance="buyer", source_sha256="0" * 64,
    rules=[Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None,
                source="buyer")],
)


def make_active_rule_set(product_id: str, unit_id: str = TEST_UNIT,
                         rules: RuleSet = DEFAULT_RULES) -> str:
    """Insert an ACTIVE rule set for a product (Task 6 adds the real rules API). Returns its id."""
    rs_id = f"RS-{product_id}-{rules.version}"
    dumped = rules.model_dump(mode="json")
    with WriteSession.begin() as s:
        s.execute(update(RuleSetRow).where(RuleSetRow.product_id == product_id,
                                           RuleSetRow.status == "active").values(status="retired"))
        s.add(RuleSetRow(rule_set_id=rs_id, unit_id=unit_id, product_id=product_id,
                         version=rules.version, status="active",
                         rule_set_json=canonical(dumped).decode("utf-8"),
                         sha256=canonical_sha256(dumped),
                         confirmed_json=json.dumps(sorted(r.defect_type for r in rules.rules)),
                         created_at=utc_now_ms(), activated_at=utc_now_ms()))
    return rs_id


# ---- contract test hooks (same names as in stub.py) -------------------------------------

def contract_reset() -> None:
    wipe()


def contract_open_batch(batch_id: str) -> None:
    make_open_batch(batch_id)


def contract_lock_batch(batch_id: str) -> None:
    set_batch_status(batch_id, "signed")
