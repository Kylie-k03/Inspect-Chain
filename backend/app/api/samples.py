"""Setup samples and the product's model (P1 Tasks 2, 4, 5). Owner: P1.

GET  /products/{product_id}/samples                       owner  all setup samples
POST /products/{product_id}/samples                       owner  add one good photo (multipart "image")
GET  /products/{product_id}/samples/health                owner  flags: outlier / near_duplicate / quality
POST /products/{product_id}/samples/{sample_id}/decision  owner  keep / remove / restore
POST /products/{product_id}/model                         owner  build (if samples changed) + calibrate
GET  /products/{product_id}/model                         staff  every model with its calibrations
GET  /products/{product_id}/drift                         staff  good items drifting towards the PASS limit?

Every route checks the product belongs to the caller's unit first (404 otherwise). The routes
are sync, so FastAPI runs them in a worker thread and model building never blocks the server.
With USE_STUBS_VISION=true the setup routes answer 501 NOT_IMPLEMENTED (the stub has no
samples); health and calibrate use the stub's fixed answers.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, UploadFile

from ..core.rbac import get_or_404
from ..core.switch import resolve
from ..db.models_core import Product
from ..deps import DbSession, OwnerP, StaffP
from ..schemas.detection import SampleFlag, Thresholds
from ..schemas.vision_api import ModelInfo, SampleDecision, SampleOut
from ..services import vision
from ..services.vision.frozen import block_model_change

MAX_IMAGE_BYTES = 15 * 1024 * 1024

router = APIRouter(prefix="/products/{product_id}", tags=["samples"])


@router.get("/samples", response_model=list[SampleOut])
def list_samples(product_id: str, db: DbSession, who: OwnerP) -> list[SampleOut]:
    get_or_404(db, Product, product_id, who)
    return resolve("vision", "list_samples")(product_id)


@router.post("/samples", response_model=SampleOut, status_code=201)
def add_sample(product_id: str, db: DbSession, who: OwnerP,
               image: Annotated[UploadFile, File()]) -> SampleOut:
    get_or_404(db, Product, product_id, who)
    data = image.file.read(MAX_IMAGE_BYTES + 1)
    return resolve("vision", "add_sample")(who.unit_id, product_id, data, who.user_id)


@router.get("/samples/health", response_model=list[SampleFlag])
def sample_health(product_id: str, db: DbSession, who: OwnerP) -> list[SampleFlag]:
    get_or_404(db, Product, product_id, who)
    return vision.health_check(product_id)


@router.post("/samples/{sample_id}/decision", response_model=SampleOut)
def decide_sample(product_id: str, sample_id: str, body: SampleDecision, db: DbSession,
                  who: OwnerP) -> SampleOut:
    get_or_404(db, Product, product_id, who)
    change = {"keep": {"kept": True}, "remove": {"status": "removed"},
              "restore": {"status": "active"}}[body.action]
    return resolve("vision", "set_sample")(product_id, sample_id, note=body.note, **change)


@router.post("/model", response_model=Thresholds)
def build_model(product_id: str, db: DbSession, who: OwnerP) -> Thresholds:
    get_or_404(db, Product, product_id, who)
    block_model_change(product_id)  # C-069: frozen thresholds stay during the demo set-up
    return vision.calibrate(product_id)


@router.get("/model", response_model=list[ModelInfo])
def list_models(product_id: str, db: DbSession, who: StaffP) -> list[ModelInfo]:
    get_or_404(db, Product, product_id, who)
    return resolve("vision", "model_history")(product_id)


@router.get("/drift")
def model_drift(product_id: str, db: DbSession, who: StaffP) -> dict:
    """Task 9: are good items scoring closer to the PASS limit than at setup?"""
    get_or_404(db, Product, product_id, who)
    return resolve("vision", "drift")(product_id)
