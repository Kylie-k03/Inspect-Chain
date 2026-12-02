"""Scan routes (Section 3.4; P1 Tasks 7, 8a). Owner: P1. Flow and rules: services/scans.py.

POST /scans                            operator  multipart: frames (1-3 files) + ScanRequest form fields
POST /scans/{serial_id}/decision       operator  defect type / pass-fail decision -> evidence record
GET  /scans/{serial_id}                staff     the scan's verdict and status (resume after a reload)
GET  /scans/{serial_id}/heatmap        staff     anomaly heatmap PNG
GET  /batches/{batch_id}/pending-scans staff     scans waiting for a decision
GET  /batches/{batch_id}/scan-flags    staff     same photo sent for two items, lot card of another lot
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse

from ..deps import OperatorP, StaffP
from ..schemas.scan_request import DecisionRequest
from ..schemas.scan_response import DecisionResponse, ScanResponse
from ..services import scans as svc

router = APIRouter(tags=["scans"])


@router.post("/scans", response_model=ScanResponse, response_model_by_alias=True)
def post_scan(
    who: OperatorP,
    frames: Annotated[list[UploadFile], File()],
    batch_id: Annotated[str, Form()],
    client_checks: Annotated[str, Form()],
    camera: Annotated[str, Form()],
    idem_key: Annotated[str, Form()],
    capture_source: Annotated[str, Form()],
    operator_guess: Annotated[str | None, Form()] = None,
) -> ScanResponse:
    req = svc.parse_request({"batch_id": batch_id, "client_checks": client_checks, "camera": camera,
                             "idem_key": idem_key, "capture_source": capture_source,
                             "operator_guess": operator_guess})
    data = [f.file.read(svc.MAX_IMAGE_BYTES + 1) for f in frames[: svc.MAX_FRAMES + 1]]
    return svc.scan(who, req, data)


@router.post("/scans/{serial_id}/decision", response_model=DecisionResponse)
def post_decision(serial_id: str, body: DecisionRequest, who: OperatorP) -> DecisionResponse:
    return svc.decide(who, serial_id, body)


@router.get("/scans/{serial_id}")
def get_scan(serial_id: str, who: StaffP) -> dict:
    return svc.scan_state(who, serial_id)


@router.get("/scans/{serial_id}/heatmap")
def get_heatmap(serial_id: str, who: StaffP) -> FileResponse:
    return FileResponse(svc.heatmap_path(who, serial_id), media_type="image/png")


@router.get("/batches/{batch_id}/pending-scans")
def pending_scans(batch_id: str, who: StaffP) -> list[dict]:
    return svc.pending_for(who, batch_id)


@router.get("/batches/{batch_id}/scan-flags")
def scan_flags(batch_id: str, who: StaffP) -> list[dict]:
    return svc.flags_for(who, batch_id)
