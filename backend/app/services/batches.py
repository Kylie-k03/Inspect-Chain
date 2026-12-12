"""Products, batches and the batch state machine. Owner: P2. P2 Task 5.

Batch life cycle (ALLOWED below; the UI may hide buttons, the server enforces this table):

    open --complete--> complete --sign (Task 8)--> signed --amend (Task 8)--> amended
      ^                    |
      +------reopen--------+

* A batch pins COPIES at creation: the active rule set (id, version, sha256), the model version
  and thresholds from vision.current_model(), the ROI and the buyer limits. A recalibration or a
  new rule-set version only affects batches created afterwards.
* Completion is refused while vision.pending_scans() lists scans waiting for an operator.
* A product's ROI is editable until its first scan (or an explicit lock). Editing it also
  refreshes the ROI pinned on that product's open batches, which by then hold no scans.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.orm import Session

from ..core.errors import DomainError
from ..core.rbac import Principal, get_or_404
from ..db.models_core import Batch, Product, Scan
from ..db.session import WriteSession
from ..schemas.batch import (
    BatchCreate,
    BatchOut,
    CaptureConfigUpdate,
    ModelPin,
    ProductOut,
    RoiTemplate,
)
from ..schemas.common import utc_now_ms
from ..schemas.rule_set import BuyerLimits
from . import vision
from .rules.store import active_rule_set
from .trust.canonical import canonical

ALLOWED: dict[str, tuple[str, ...]] = {
    "open": ("complete",),
    "complete": ("open", "signed"),
    "signed": ("amended",),
    "amended": (),
}

# What each role may do with a batch in each status. The UI shows only these buttons; the
# server enforces the same rules in transition() and the routes (tests/p2/test_hardening.py).
ACTIONS: dict[str, dict[str, tuple[str, ...]]] = {
    "owner": {"open": ("complete",), "complete": ("reopen", "sign"),
              "signed": ("amend", "download"), "amended": ("amend", "download")},
    "operator": {"open": ("scan",), "complete": (), "signed": ("download",),
                 "amended": ("download",)},
    "buyer": {"open": (), "complete": (), "signed": ("download",), "amended": ("download",)},
}


def allowed_actions(status: str, role: str) -> list[str]:
    return list(ACTIONS.get(role, {}).get(status, ()))


# ---- helpers ------------------------------------------------------------------------------

def _dump(model) -> str:
    return canonical(model.model_dump(mode="json")).decode("utf-8")


def _load(text_value: str | None) -> Any:
    return json.loads(text_value) if text_value else None


def next_id(s: Session, column, prefix: str, width: int, start: int) -> str:
    """Smallest free id of the form <prefix><n> with n >= start, unique across ALL units, so a
    taken id never has to be reported back (that would reveal another unit's data)."""
    n = start
    while True:
        candidate = f"{prefix}{n:0{width}d}"
        if s.scalar(select(column).where(column == candidate)) is None:
            return candidate
        n += 1


def transition(batch: Batch, new: str) -> None:
    """Raise BAD_TRANSITION unless status -> new is allowed."""
    if new not in ALLOWED[batch.status]:
        raise DomainError("BAD_TRANSITION", f"a {batch.status} batch cannot become {new}",
                          {"from": batch.status, "to": new, "allowed": list(ALLOWED[batch.status])})


# ---- products -----------------------------------------------------------------------------

def roi_is_locked(s: Session, product: Product) -> bool:
    if product.roi_locked:
        return True
    has_scan = s.scalar(select(exists().where(
        Scan.batch_id == Batch.batch_id, Batch.product_id == product.product_id)))
    return bool(has_scan)


def product_out(s: Session, p: Product) -> ProductOut:
    rs = active_rule_set(s, p.product_id)
    return ProductOut(
        product_id=p.product_id, name=p.name,
        roi=RoiTemplate.model_validate(_load(p.roi_json)) if p.roi_json else None,
        roi_locked=roi_is_locked(s, p),
        glare_baseline_pct=p.glare_baseline_pct, detection_limit_pct=p.detection_limit_pct,
        capture_config=_load(p.capture_config_json), camera_profile=_load(p.camera_profile_json),
        active_rule_set_version=rs.version if rs else None,
    )


def create_product(who: Principal, name: str) -> ProductOut:
    with WriteSession.begin() as s:
        count = s.query(Product).filter(Product.unit_id == who.unit_id).count()
        pid = next_id(s, Product.product_id, "P-", 2, count + 1)
        p = Product(product_id=pid, unit_id=who.unit_id, name=name.strip(), created_at=utc_now_ms())
        s.add(p)
        s.flush()
        return product_out(s, p)


def set_roi(who: Principal, product_id: str, roi: RoiTemplate) -> ProductOut:
    with WriteSession.begin() as s:
        p = get_or_404(s, Product, product_id, who)
        if roi_is_locked(s, p):
            raise DomainError("BAD_TRANSITION",
                              "the ROI is locked: scans exist or the owner locked it. "
                              "Changing it would change what every severity percentage means.",
                              {"product_id": product_id})
        p.roi_json = _dump(roi)
        # open batches of this product hold no scans (else the ROI would be locked): re-pin
        s.execute(update(Batch).where(Batch.product_id == product_id, Batch.status == "open")
                  .values(roi_json=p.roi_json))
        s.flush()
        return product_out(s, p)


def lock_roi(who: Principal, product_id: str) -> ProductOut:
    with WriteSession.begin() as s:
        p = get_or_404(s, Product, product_id, who)
        if not p.roi_json:
            raise DomainError("BAD_TRANSITION", "set the ROI before locking it")
        p.roi_locked = True
        s.flush()
        return product_out(s, p)


def set_capture_config(who: Principal, product_id: str, body: CaptureConfigUpdate) -> ProductOut:
    with WriteSession.begin() as s:
        p = get_or_404(s, Product, product_id, who)
        fields = body.model_fields_set
        if "glare_baseline_pct" in fields:
            p.glare_baseline_pct = body.glare_baseline_pct
        if "detection_limit_pct" in fields:
            p.detection_limit_pct = body.detection_limit_pct
        if "capture_config" in fields:
            p.capture_config_json = json.dumps(body.capture_config, sort_keys=True) \
                if body.capture_config is not None else None
        if "camera_profile" in fields:
            p.camera_profile_json = json.dumps(body.camera_profile, sort_keys=True) \
                if body.camera_profile is not None else None
        s.flush()
        return product_out(s, p)


# ---- batches ------------------------------------------------------------------------------

def _threshold_label(b: Batch) -> str | None:
    """Display label of the batch's pinned thresholds (C-070). Never blocks a batch response."""
    try:
        return vision.threshold_label(b.model_version, b.threshold_pass, b.threshold_unsure)
    except DomainError:
        return None


def batch_out(b: Batch, who: Principal | None = None) -> BatchOut:
    return BatchOut(
        allowed_actions=allowed_actions(b.status, who.role.value) if who else [],
        batch_id=b.batch_id, product_id=b.product_id, lot_id=b.lot_id, size=b.size,
        status=b.status, record_count=b.record_count, chain_tip=b.chain_tip,
        model_version=b.model_version, threshold_pass=b.threshold_pass,
        threshold_unsure=b.threshold_unsure, threshold_status=b.threshold_status,
        threshold_label=_threshold_label(b),
        rule_set_version=b.rule_set_version, rules_sha256=b.rules_sha256,
        roi=RoiTemplate.model_validate(_load(b.roi_json)) if b.roi_json else None,
        buyer_limits=BuyerLimits.model_validate(_load(b.buyer_limits_json))
        if b.buyer_limits_json else None,
        seeded=b.seeded, created_at=b.created_at, completed_at=b.completed_at,
        signed_at=b.signed_at,
    )


def create_batch(who: Principal, body: BatchCreate) -> BatchOut:
    with WriteSession.begin() as s:
        p = get_or_404(s, Product, body.product_id, who)
        if not p.roi_json:
            raise DomainError("BAD_TRANSITION", "product setup incomplete: set the ROI first",
                              {"product_id": p.product_id})
        rs = active_rule_set(s, p.product_id)
        if rs is None:
            raise DomainError("RULESET_MISSING",
                              "no active rule set for this product: confirm the buyer rules first",
                              {"product_id": p.product_id})
        raw = vision.current_model(p.product_id)
        try:
            pin = ModelPin.model_validate(raw)
        except ValueError as exc:
            raise DomainError("BAD_SHAPE", f"vision.current_model returned an invalid pin: {exc}") from exc

        count = s.query(Batch).filter(Batch.unit_id == who.unit_id).count()
        b = Batch(
            batch_id=next_id(s, Batch.batch_id, "B-", 3, count + 1),
            unit_id=who.unit_id, product_id=p.product_id, lot_id=body.lot_id.strip(),
            size=body.size, status="open", chain_tip=None, record_count=0,
            model_version=pin.model_version, threshold_pass=pin.threshold_pass,
            threshold_unsure=pin.threshold_unsure, threshold_status=pin.status,
            rule_set_id=rs.rule_set_id, rule_set_version=rs.version, rules_sha256=rs.sha256,
            roi_json=p.roi_json,
            buyer_limits_json=_dump(body.buyer_limits) if body.buyer_limits else None,
            seeded=False, created_at=utc_now_ms(),
        )
        s.add(b)
        s.flush()
        return batch_out(b, who)


def complete_batch(who: Principal, batch_id: str) -> BatchOut:
    with WriteSession.begin() as s:  # serialised with chain appends
        b = get_or_404(s, Batch, batch_id, who)
        transition(b, "complete")
        pending = list(vision.pending_scans(batch_id))
        if pending:
            raise DomainError("PENDING_SCANS",
                              f"{len(pending)} scan(s) still wait for an operator decision",
                              {"pending": pending})
        b.status = "complete"
        b.completed_at = utc_now_ms()
        s.flush()
        return batch_out(b, who)


def reopen_batch(who: Principal, batch_id: str) -> BatchOut:
    with WriteSession.begin() as s:
        b = get_or_404(s, Batch, batch_id, who)
        transition(b, "open")
        b.status = "open"
        b.completed_at = None
        s.flush()
        return batch_out(b, who)
