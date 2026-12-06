"""Mid-shift alert routes. Owner: P3. P3 Task 7.

GET /batches/{batch_id}/alerts    evaluate, store new alerts, return every stored alert

Owner only (OwnerP): alerts name operators and their override rates, so operators and buyers
are refused with 403 by the role guard; another unit's batch is 404 (get_or_404). Works on
open batches too: the alerts are mid-shift. A plain list, because the dashboard (P2) maps over
it. Evaluating again stores nothing new (the dedupe key), so polling is safe.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..core.rbac import get_or_404
from ..db.models_core import Batch
from ..db.session import SessionLocal
from ..deps import OwnerP
from ..workers.alert_worker import AlertOut, alerts_for

router = APIRouter(tags=["alerts"])


@router.get("/batches/{batch_id}/alerts", response_model=list[AlertOut])
def read_alerts(batch_id: str, who: OwnerP) -> list[AlertOut]:
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)  # other unit: 404
    return alerts_for(batch_id)
