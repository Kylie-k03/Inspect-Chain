"""Rule drafting from the buyer's specification. Owner: P3 (Task 6).

POST /products/{product_id}/rule-draft     owner: {"source_text": "..."} -> RuleDraftOut

Returns a DRAFT and saves nothing. The owner fixes anything marked "owner must enter" and then
saves the rules with POST /products/{product_id}/rule-sets (provenance "buyer", the same
source_text), where each rule still needs the owner's confirmation before activation (R-10).
Another unit's product is 404; operators and buyers get 403.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from ..agents.rule_drafting import MAX_TEXT, RuleDraftOut, draft_rules
from ..core.rbac import get_or_404
from ..db.models_core import Product
from ..db.session import SessionLocal
from ..deps import OwnerP

router = APIRouter(tags=["rules"])


class RuleDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_text: str = Field(min_length=3, max_length=MAX_TEXT)


@router.post("/products/{product_id}/rule-draft", response_model=RuleDraftOut)
def post_rule_draft(product_id: str, body: RuleDraftIn, who: OwnerP) -> RuleDraftOut:
    with SessionLocal() as s:
        get_or_404(s, Product, product_id, who)
    return draft_rules(body.source_text)
