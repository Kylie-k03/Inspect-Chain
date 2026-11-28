"""Rule sets in the database: versions, confirmation, activation, and the rule set a batch
pinned. Owner: P2. P2 Task 6.

* A rule set is never edited. Any change is a new version (v1, v2, ...) with a new sha256.
* Every rule starts unconfirmed. Only a draft whose rules are ALL confirmed by the owner can
  be activated; activating it retires the previous active version of that product. Drafts
  from P3's rule-drafting agent go through exactly this path.
* Loading a rule set re-hashes it: a row edited behind the app's back raises VERIFY_FAILED.
* Batches keep the version they pinned at creation, whatever happens here later.
"""

from __future__ import annotations

import json
import unicodedata

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ...core.errors import DomainError
from ...core.rbac import Principal, get_or_404, scoped
from ...db.models_core import Batch, Product, RuleSetRow
from ...db.session import SessionLocal, WriteSession
from ...schemas.common import utc_now_ms
from ...schemas.rule_set import Rule, RuleSet
from ...schemas.rules_api import RuleOut, RuleSetCreate, RuleSetOut
from ..trust.canonical import canonical, canonical_sha256, sha256_hex
from .engine import rule_id


def load_rule_set(row: RuleSetRow) -> RuleSet:
    """Parse a stored rule set and check it still matches its hash."""
    data = json.loads(row.rule_set_json)
    if canonical_sha256(data) != row.sha256:
        raise DomainError("VERIFY_FAILED", f"rule set {row.rule_set_id} does not match its hash",
                          {"rule_set_id": row.rule_set_id})
    return RuleSet.model_validate(data)


def rule_set_out(row: RuleSetRow) -> RuleSetOut:
    rs = load_rule_set(row)
    confirmed = set(json.loads(row.confirmed_json or "[]"))
    return RuleSetOut(
        rule_set_id=row.rule_set_id, product_id=row.product_id, version=row.version,
        status=row.status, provenance=rs.provenance, source_sha256=rs.source_sha256,
        sha256=row.sha256,
        rules=[RuleOut(rule_id=rule_id(r.defect_type, rs.version), confirmed=r.defect_type in confirmed,
                       **r.model_dump(mode="json")) for r in rs.rules],
        all_confirmed=all(r.defect_type in confirmed for r in rs.rules),
        created_at=row.created_at, activated_at=row.activated_at,
    )


def _source_sha(body: RuleSetCreate) -> str:
    if body.source_sha256:
        return body.source_sha256
    return sha256_hex(unicodedata.normalize("NFC", body.source_text or "").encode("utf-8"))


def create_version(who: Principal, product_id: str, body: RuleSetCreate) -> RuleSetOut:
    with WriteSession.begin() as s:
        product = get_or_404(s, Product, product_id, who)
        n = s.query(RuleSetRow).filter(RuleSetRow.product_id == product.product_id).count() + 1
        version = f"v{n}"
        rs = RuleSet(version=version, provenance=body.provenance, source_sha256=_source_sha(body),
                     rules=[Rule.model_validate(r.model_dump()) for r in body.rules])
        dumped = rs.model_dump(mode="json")
        row = RuleSetRow(
            rule_set_id=f"RS-{product.product_id}-{version}", unit_id=who.unit_id,
            product_id=product.product_id, version=version, status="draft",
            rule_set_json=canonical(dumped).decode("utf-8"), sha256=canonical_sha256(dumped),
            confirmed_json="[]", created_at=utc_now_ms(),
        )
        s.add(row)
        s.flush()
        return rule_set_out(row)


def confirm_rule(who: Principal, rule_set_id: str, defect_type: str) -> RuleSetOut:
    with WriteSession.begin() as s:
        row = get_or_404(s, RuleSetRow, rule_set_id, who)
        if row.status != "draft":
            raise DomainError("BAD_TRANSITION", f"rule set {rule_set_id} is {row.status}: "
                              "create a new version to change it")
        rs = load_rule_set(row)
        if rs.get(defect_type) is None:
            raise DomainError("NOT_FOUND", f"no rule for {defect_type!r} in {rule_set_id}")
        confirmed = set(json.loads(row.confirmed_json or "[]")) | {defect_type}
        row.confirmed_json = json.dumps(sorted(confirmed))
        s.flush()
        return rule_set_out(row)


def activate(who: Principal, rule_set_id: str) -> RuleSetOut:
    with WriteSession.begin() as s:
        row = get_or_404(s, RuleSetRow, rule_set_id, who)
        if row.status != "draft":
            raise DomainError("BAD_TRANSITION", f"only a draft can be activated; this is {row.status}")
        out = rule_set_out(row)
        if not out.rules:
            raise DomainError("BAD_TRANSITION", "a rule set needs at least one rule")
        missing = [r.defect_type for r in out.rules if not r.confirmed]
        if missing:
            raise DomainError("NOT_APPROVED", "every rule must be confirmed by the owner first",
                              {"unconfirmed": missing})
        s.execute(update(RuleSetRow).where(RuleSetRow.product_id == row.product_id,
                                           RuleSetRow.status == "active").values(status="retired"))
        s.flush()
        row.status = "active"
        row.activated_at = utc_now_ms()
        s.flush()
        return rule_set_out(row)


def list_versions(s: Session, who: Principal, product_id: str) -> list[RuleSetOut]:
    get_or_404(s, Product, product_id, who)
    rows = s.scalars(scoped(RuleSetRow, who).where(RuleSetRow.product_id == product_id)
                     .order_by(RuleSetRow.created_at, RuleSetRow.rule_set_id))
    return [rule_set_out(r) for r in rows]


def pinned_rule_set(batch_id: str) -> RuleSet | None:
    """The rule set a batch pinned at creation (for the scan decision route), hash-checked.
    The caller has already checked access to the batch."""
    with SessionLocal() as s:
        batch = s.get(Batch, batch_id)
        if batch is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} does not exist")
        if batch.rule_set_id is None:
            return None
        row = s.get(RuleSetRow, batch.rule_set_id)
        rs = load_rule_set(row)
        if row.sha256 != batch.rules_sha256:
            raise DomainError("VERIFY_FAILED", "the batch's pinned rule-set hash does not match")
        return rs


def active_rule_set(s: Session, product_id: str) -> RuleSetRow | None:
    return s.scalar(select(RuleSetRow).where(RuleSetRow.product_id == product_id,
                                             RuleSetRow.status == "active"))
