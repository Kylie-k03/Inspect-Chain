"""Sign-off routes. Owner: P2. P2 Task 8. The ONLY route module allowed to sign.

POST /signoff/key                          owner  create the unit signing key (password re-entry)
GET  /signoff/key                          staff  public key and fingerprint
POST /batches/{batch_id}/sign              owner  sign + lock a completed batch, message the buyer
GET  /batches/{batch_id}/signature         any    signature, signed manifest (+ message status for staff)
POST /batches/{batch_id}/notify            owner  retry / redirect the buyer message
POST /batches/{batch_id}/amendments        owner  add a signed, labelled amendment
GET  /batches/{batch_id}/amendments        any    list amendments
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Request

from ..deps import AnyP, OwnerP, StaffP
from ..schemas.auth import BuyerLinkOut
from ..schemas.signoff import (
    AmendmentCreate,
    AmendmentOut,
    KeyOut,
    NotificationOut,
    NotifyRequest,
    PasswordBody,
    SignatureOut,
    SignOffOut,
    SignRequest,
)
from ..services.trust import signoff
from ..services.trust.keys import format_fingerprint

router = APIRouter(tags=["signoff"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _key_out(row) -> KeyOut:
    return KeyOut(unit_id=row.unit_id, owner_user_id=row.owner_user_id, public_key=row.public_key,
                  fingerprint=row.fingerprint, fingerprint_display=format_fingerprint(row.fingerprint),
                  created_at=row.created_at)


def _note(msg) -> NotificationOut:
    return NotificationOut(message_id=msg.message_id, status=msg.status, to_address=msg.to_address,
                           subject=msg.subject, body=msg.body, attempts=msg.attempts,
                           last_error=msg.last_error, sent_at=msg.sent_at)


@router.post("/signoff/key", response_model=KeyOut, status_code=201)
def create_key(body: PasswordBody, request: Request, who: OwnerP) -> KeyOut:
    return _key_out(signoff.create_key(who, body.password, _ip(request)))


@router.get("/signoff/key", response_model=KeyOut)
def read_key(who: StaffP) -> KeyOut:
    return _key_out(signoff.read_key(who))


@router.post("/batches/{batch_id}/sign", response_model=SignOffOut)
def sign(batch_id: str, body: SignRequest, request: Request, who: OwnerP) -> SignOffOut:
    res = signoff.sign_batch(batch_id, who, body.password, ip=_ip(request),
                             buyer_email=body.buyer_email, buyer_label=body.buyer_label)
    _, msg = signoff.read_signature(who, batch_id)
    link = None
    if res.buyer_link_jti:
        link = BuyerLinkOut(jti=res.buyer_link_jti, batch_id=batch_id,
                            buyer_label=body.buyer_label or body.buyer_email,
                            expires_at=res.buyer_link_expires, revoked=False,
                            token=res.buyer_link_token)
    return SignOffOut(batch_id=batch_id, status="signed", signature=res.signature,
                      notification=_note(msg), buyer_link=link, report=res.report_status)


@router.get("/batches/{batch_id}/signature", response_model=SignatureOut)
def read_signature(batch_id: str, who: AnyP) -> SignatureOut:
    row, msg = signoff.read_signature(who, batch_id)
    return SignatureOut(batch_id=batch_id, signature=signoff.signature_model(row),
                        report_manifest=json.loads(row.manifest_json),
                        notification=_note(msg) if msg else None)


@router.post("/batches/{batch_id}/notify", response_model=NotificationOut)
def notify(batch_id: str, body: NotifyRequest, who: OwnerP) -> NotificationOut:
    return _note(signoff.resend(who, batch_id, body.buyer_email))


@router.post("/batches/{batch_id}/amendments", response_model=AmendmentOut, status_code=201)
def add_amendment(batch_id: str, body: AmendmentCreate, request: Request,
                  who: OwnerP) -> AmendmentOut:
    am = signoff.add_amendment(batch_id, who, body.password, body.kind, body.reason,
                               body.details, _ip(request))
    return AmendmentOut(**signoff.amendment_dict(am))


@router.get("/batches/{batch_id}/amendments", response_model=list[AmendmentOut])
def list_amendments(batch_id: str, who: AnyP) -> list[AmendmentOut]:
    return [AmendmentOut(**signoff.amendment_dict(a)) for a in signoff.list_amendments(who, batch_id)]
