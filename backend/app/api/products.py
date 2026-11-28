"""Product routes. Owner: P2. P2 Task 5.

POST /products                              owner   create a product profile
GET  /products                              staff   list the unit's products
GET  /products/{product_id}                 staff   one product
PUT  /products/{product_id}/roi             owner   set the ROI (refused once locked)
POST /products/{product_id}/roi/lock        owner   lock the ROI explicitly
PUT  /products/{product_id}/capture-config  owner   glare baseline, detection limit, gate config
"""

from __future__ import annotations

from fastapi import APIRouter

from ..core.rbac import get_or_404, scoped
from ..db.models_core import Product
from ..deps import DbSession, OwnerP, StaffP
from ..schemas.batch import CaptureConfigUpdate, ProductCreate, ProductOut, RoiTemplate
from ..services import batches as svc

router = APIRouter(prefix="/products", tags=["products"])


@router.post("", response_model=ProductOut, status_code=201)
def create_product(body: ProductCreate, who: OwnerP) -> ProductOut:
    return svc.create_product(who, body.name)


@router.get("", response_model=list[ProductOut])
def list_products(db: DbSession, who: StaffP) -> list[ProductOut]:
    return [svc.product_out(db, p)
            for p in db.scalars(scoped(Product, who).order_by(Product.product_id))]


@router.get("/{product_id}", response_model=ProductOut)
def read_product(product_id: str, db: DbSession, who: StaffP) -> ProductOut:
    return svc.product_out(db, get_or_404(db, Product, product_id, who))


@router.put("/{product_id}/roi", response_model=ProductOut)
def set_roi(product_id: str, body: RoiTemplate, who: OwnerP) -> ProductOut:
    return svc.set_roi(who, product_id, body)


@router.post("/{product_id}/roi/lock", response_model=ProductOut)
def lock_roi(product_id: str, who: OwnerP) -> ProductOut:
    return svc.lock_roi(who, product_id)


@router.put("/{product_id}/capture-config", response_model=ProductOut)
def set_capture_config(product_id: str, body: CaptureConfigUpdate, who: OwnerP) -> ProductOut:
    return svc.set_capture_config(who, product_id, body)
