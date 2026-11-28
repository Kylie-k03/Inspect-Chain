"""Rules routes. Owner: P2. P2 Task 6.

GET  /products/{product_id}/rule-sets                       staff  all versions
POST /products/{product_id}/rule-sets                       owner  new draft version
GET  /rule-sets/{rule_set_id}                               staff  one version
POST /rule-sets/{rule_set_id}/rules/{defect_type}/confirm   owner  confirm one rule
POST /rule-sets/{rule_set_id}/activate                      owner  all confirmed -> active
GET  /products/{product_id}/limit-samples                   staff  boundary items
POST /products/{product_id}/limit-samples                   owner  upload (multipart)
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from ..core.rbac import get_or_404
from ..db.models_core import RuleSetRow
from ..deps import DbSession, OwnerP, StaffP
from ..schemas.rules_api import DefectType, LimitKind, LimitSampleOut, RuleSetCreate, RuleSetOut
from ..services.rules import limit_samples, store

router = APIRouter(tags=["rules"])


@router.get("/products/{product_id}/rule-sets", response_model=list[RuleSetOut])
def list_rule_sets(product_id: str, db: DbSession, who: StaffP) -> list[RuleSetOut]:
    return store.list_versions(db, who, product_id)


@router.post("/products/{product_id}/rule-sets", response_model=RuleSetOut, status_code=201)
def create_rule_set(product_id: str, body: RuleSetCreate, who: OwnerP) -> RuleSetOut:
    return store.create_version(who, product_id, body)


@router.get("/rule-sets/{rule_set_id}", response_model=RuleSetOut)
def read_rule_set(rule_set_id: str, db: DbSession, who: StaffP) -> RuleSetOut:
    return store.rule_set_out(get_or_404(db, RuleSetRow, rule_set_id, who))


@router.post("/rule-sets/{rule_set_id}/rules/{defect_type}/confirm", response_model=RuleSetOut)
def confirm_rule(rule_set_id: str, defect_type: str, who: OwnerP) -> RuleSetOut:
    return store.confirm_rule(who, rule_set_id, defect_type)


@router.post("/rule-sets/{rule_set_id}/activate", response_model=RuleSetOut)
def activate_rule_set(rule_set_id: str, who: OwnerP) -> RuleSetOut:
    return store.activate(who, rule_set_id)


@router.get("/products/{product_id}/limit-samples", response_model=list[LimitSampleOut])
def list_limit_samples(product_id: str, db: DbSession, who: StaffP) -> list[LimitSampleOut]:
    return limit_samples.list_samples(db, who, product_id)


@router.post("/products/{product_id}/limit-samples", response_model=LimitSampleOut,
             status_code=201)
def upload_limit_sample(
    product_id: str,
    who: OwnerP,
    defect_type: Annotated[DefectType, Form()],
    kind: Annotated[LimitKind, Form()],
    image: Annotated[UploadFile, File()],
) -> LimitSampleOut:
    # sync route: FastAPI runs it in a worker thread, so DB and detector calls never block
    data = image.file.read(limit_samples.MAX_IMAGE_BYTES + 1)
    return limit_samples.upload(who, product_id, defect_type, kind, data)
