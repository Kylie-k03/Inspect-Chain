"""Limit samples: the worst acceptable and the least unacceptable item per defect type.
Owner: P2. P2 Task 6 (stretch).

The photo is scored by P1's detector (vision.detect) and stored with the model_version it
was scored under. It is stale once the product's current model differs. agrees_with_rule
checks the physical boundary against the active rule's area limit:
    worst acceptable    area <= max_area_pct
    least unacceptable  area >  max_area_pct
Images stay on the premises: data/limit_samples/<unit>/<sha256>.
"""

from __future__ import annotations

import hashlib
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.errors import DomainError
from ...core.rbac import Principal, get_or_404, scoped
from ...db.models_core import LimitSample, Product
from ...db.session import SessionLocal, WriteSession
from ...schemas.common import fmt6, utc_now_ms
from ...schemas.detection import DetectionResult
from ...schemas.rules_api import LimitSampleOut
from .. import vision
from .store import active_rule_set, load_rule_set

MAX_IMAGE_BYTES = 15 * 1024 * 1024


def _current_model_version(product_id: str) -> str | None:
    try:
        return vision.current_model(product_id)["model_version"]
    except DomainError as exc:
        if exc.code.value == "NOT_IMPLEMENTED":
            return None
        raise


def _agrees(s: Session, ls: LimitSample) -> bool | None:
    row = active_rule_set(s, ls.product_id)
    rule = load_rule_set(row).get(ls.defect_type) if row else None
    if rule is None or rule.max_area_pct is None:
        return None
    area, limit = Decimal(ls.area_pct), Decimal(rule.max_area_pct)
    return area <= limit if ls.kind == "worst_acceptable" else area > limit


def sample_out(s: Session, ls: LimitSample, current_version: str | None) -> LimitSampleOut:
    return LimitSampleOut(
        limit_id=ls.limit_id, product_id=ls.product_id, defect_type=ls.defect_type,
        kind=ls.kind, image_sha256=ls.image_sha256, score=ls.score, area_pct=ls.area_pct,
        model_version=ls.model_version, created_at=ls.created_at,
        stale=None if current_version is None else ls.model_version != current_version,
        agrees_with_rule=_agrees(s, ls),
    )


def upload(who: Principal, product_id: str, defect_type: str, kind: str,
           image: bytes) -> LimitSampleOut:
    if not image:
        raise DomainError("BAD_SHAPE", "empty image")
    if len(image) > MAX_IMAGE_BYTES:
        raise DomainError("BAD_SHAPE", "image larger than 15 MB")
    with SessionLocal() as s:  # access check before any detector work
        get_or_404(s, Product, product_id, who)

    sha = hashlib.sha256(image).hexdigest()  # bytes as received, before any decoding
    det = DetectionResult.model_validate(vision.detect([image], product_id))
    if not det.ok:
        code = "GLARE_LOCK" if det.reason == "glare_lock" else "GATE_FAILED"
        raise DomainError(code, "the limit sample photo could not be scored",
                          {"reason": det.reason, "messages": det.gate.messages})
    area = fmt6(sum((Decimal(r.area_pct_of_roi) for r in det.regions), Decimal(0)))

    folder = get_settings().DATA_DIR / "limit_samples" / who.unit_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / sha).write_bytes(image)

    with WriteSession.begin() as s:
        get_or_404(s, Product, product_id, who)
        ls = s.scalar(select(LimitSample).where(LimitSample.product_id == product_id,
                                                LimitSample.defect_type == defect_type,
                                                LimitSample.kind == kind))
        if ls is None:
            ls = LimitSample(limit_id=f"LS-{uuid.uuid4().hex[:12]}", unit_id=who.unit_id,
                             product_id=product_id, defect_type=defect_type, kind=kind)
            s.add(ls)
        ls.image_sha256, ls.score, ls.area_pct = sha, det.score, area
        ls.model_version, ls.created_at = det.model_version, utc_now_ms()
        s.flush()
        return sample_out(s, ls, det.model_version)


def list_samples(s: Session, who: Principal, product_id: str) -> list[LimitSampleOut]:
    get_or_404(s, Product, product_id, who)
    current = _current_model_version(product_id)
    rows = s.scalars(scoped(LimitSample, who).where(LimitSample.product_id == product_id)
                     .order_by(LimitSample.defect_type, LimitSample.kind))
    return [sample_out(s, ls, current) for ls in rows]
