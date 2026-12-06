"""Owner sign-off, batch lock, amendments. Owner: P2. P2 Task 8.

RESTRICTED: only api/signoff.py (and trust/impl.py for the contract function) may import this.

sign_batch, in this order:
  1. access check (another unit's batch is 404 before anything else)
  2. password re-entry (counts towards login lockout), unlock the unit key
  3. ONE write-locked transaction:
       status must be complete, no pending scans, chain re-verified and its tip == batch tip,
       report.manifest() built FIRST, covers = {root, rules, manifest, lot}, sign,
       store signature + manifest, status -> signed, queue the buyer message
     Any failure rolls everything back: a half-signed batch cannot exist.
  4. after commit, best effort: send the message, build the PDF. Neither can undo the signature.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from sqlalchemy import func, select

from ...config import get_settings
from ...core.errors import DomainError
from ...core.rbac import Principal, Role, get_or_404, scoped
from ...core.security import (
    BUYER_LINK_DEFAULT_HOURS,
    check_lockout,
    create_buyer_token,
    now,
    record_attempt,
    verify_secret,
)
from ...db.models_core import (
    Amendment,
    Batch,
    BuyerLink,
    OutboxMessage,
    SignatureRow,
    SigningKey,
    Unit,
    User,
)
from ...db.session import SessionLocal, WriteSession
from ...schemas.bundle import Signature, SignatureCovers
from ...schemas.common import utc_now_ms
from .. import report, vision
from ..batches import transition
from . import notify
from .append import records_for_batch
from .canonical import CanonicalError, canonical, canonical_sha256
from .hashchain import verify
from .keys import amendment_message, fingerprint
from .signing import generate_key, key_path, load_key, public_key_raw, sign_bytes, sign_covers

log = logging.getLogger("inspect_chain.signoff")


@dataclass
class SignOffResult:
    signature: Signature
    message_id: str
    buyer_link_jti: str | None
    buyer_link_token: str | None
    buyer_link_expires: int | None
    report_status: str


# ---- shared steps -------------------------------------------------------------------------

def _require_owner(who: Principal) -> None:
    if who.role is not Role.OWNER:
        raise DomainError("FORBIDDEN", "only the unit owner can sign")


def reauth(who: Principal, password: str, ip: str) -> None:
    """Password re-entry. Failures count towards the login lockout."""
    with SessionLocal() as s:
        user = s.get(User, who.user_id)
        if user is None or not user.active:
            raise DomainError("REAUTH_FAILED", "password did not match")
        check_lockout(s, who.unit_id, user.name, ip)
        ok = verify_secret(user.secret_hash, password)
        record_attempt(s, who.unit_id, user.name, ip, success=ok)
    if not ok:
        raise DomainError("REAUTH_FAILED", "password did not match")


def _unlock(who: Principal, password: str):
    key = load_key(who.unit_id, password)
    with SessionLocal() as s:
        row = s.get(SigningKey, who.unit_id)
    if row is None or row.fingerprint != fingerprint(public_key_raw(key)):
        raise DomainError("SIGNING_KEY_MISSING",
                          "the key file does not match the unit's registered signing key")
    return key


# ---- unit key -----------------------------------------------------------------------------

def create_key(who: Principal, password: str, ip: str = "unknown") -> SigningKey:
    _require_owner(who)
    reauth(who, password, ip)
    with SessionLocal() as s:
        if s.get(SigningKey, who.unit_id) is not None or key_path(who.unit_id).exists():
            raise DomainError("DUPLICATE_REQUEST", "this unit already has a signing key")
    key = generate_key(who.unit_id, password)  # file first; removed again if the DB step fails
    pub = public_key_raw(key)
    try:
        with WriteSession.begin() as s:
            row = SigningKey(unit_id=who.unit_id, owner_user_id=who.user_id, public_key=pub.hex(),
                             fingerprint=fingerprint(pub), created_at=utc_now_ms())
            s.add(row)
            s.get(Unit, who.unit_id).owner_key_fingerprint = row.fingerprint
        return row
    except Exception:
        key_path(who.unit_id).unlink(missing_ok=True)
        raise


def read_key(who: Principal) -> SigningKey:
    with SessionLocal() as s:
        row = s.get(SigningKey, who.unit_id)
    if row is None:
        raise DomainError("NOT_FOUND", "this unit has no signing key yet")
    return row


# ---- sign-off -----------------------------------------------------------------------------

def _manifest(batch_id: str) -> tuple[dict[str, Any], str]:
    manifest = report.manifest(batch_id)
    if not isinstance(manifest, dict):
        raise DomainError("BAD_SHAPE", "report.manifest() must return a JSON object")
    if manifest.get("batch_id", batch_id) != batch_id:
        raise DomainError("BAD_SHAPE", "report.manifest() returned another batch's manifest")
    try:
        text = canonical(manifest).decode("utf-8")
    except CanonicalError as exc:
        raise DomainError("BAD_SHAPE", f"report manifest cannot be hashed: {exc}") from exc
    return manifest, text


def sign_batch(batch_id: str, who: Principal, password: str, *, ip: str = "unknown",
               buyer_email: str | None = None, buyer_label: str | None = None) -> SignOffResult:
    _require_owner(who)
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)  # 404 for another unit's batch, before the password
    reauth(who, password, ip)
    key = _unlock(who, password)

    link_jti = link_token = link_exp = None
    with WriteSession.begin() as s:
        b = get_or_404(s, Batch, batch_id, who)
        transition(b, "signed")  # only a complete batch; a second attempt is BAD_TRANSITION
        if not b.rules_sha256:
            raise DomainError("BAD_TRANSITION", "the batch has no pinned rule set")
        if b.record_count == 0:
            raise DomainError("BAD_TRANSITION", "the batch has no records to sign")
        pending = list(vision.pending_scans(batch_id))
        if pending:
            raise DomainError("PENDING_SCANS", "scans still wait for a decision", {"pending": pending})

        records = records_for_batch(batch_id, s)
        check = verify(records)
        if not check.ok or check.tip != b.chain_tip or len(records) != b.record_count:
            raise DomainError("VERIFY_FAILED", "the stored chain does not verify; nothing was signed",
                              {"reason": check.reason})

        manifest, manifest_text = _manifest(batch_id)  # built BEFORE signing, covered by it
        covers = SignatureCovers(root=b.chain_tip, rules=b.rules_sha256,
                                 manifest=canonical_sha256(manifest), lot=b.lot_id)
        sig = sign_covers(key, covers, utc_now_ms())
        s.add(SignatureRow(batch_id=batch_id, unit_id=b.unit_id, public_key=sig.public_key,
                           fingerprint=sig.fingerprint, value=sig.value,
                           covers_json=canonical(covers.model_dump(mode="json")).decode("utf-8"),
                           manifest_json=manifest_text, signed_by=who.user_id,
                           signed_at=sig.signed_at))
        b.status, b.signed_at = "signed", sig.signed_at

        link_url = None
        if buyer_email:
            link_jti, link_exp = uuid.uuid4().hex, now() + BUYER_LINK_DEFAULT_HOURS * 3600
            s.add(BuyerLink(jti=link_jti, unit_id=b.unit_id, batch_id=batch_id,
                            buyer_label=buyer_label or buyer_email, created_by=who.user_id,
                            created_at=utc_now_ms(), expires_at=link_exp, revoked=False))
            link_token = create_buyer_token(b.unit_id, batch_id, link_jti, link_exp)
            link_url = f"{get_settings().PUBLIC_BASE_URL.rstrip('/')}/buyer#token={link_token}"
        subject, body = notify.compose(b, b.chain_tip, sig.fingerprint, sig.signed_at, link_url)
        message_id = notify.queue(s, b, buyer_email, subject, body).message_id

    # ---- after commit: best effort, never undoes the signature ----
    notify.deliver(message_id)
    try:
        report_status = f"built: {PurePath(str(report.build(batch_id))).name}"  # no server path to the client
    except DomainError as exc:
        report_status = ("report builder not available yet" if exc.code.value == "NOT_IMPLEMENTED"
                         else f"report not built: {exc.message}")
    except Exception as exc:  # noqa: BLE001
        log.exception("report.build failed for %s", batch_id)
        report_status = f"report not built: {type(exc).__name__}"
    return SignOffResult(sig, message_id, link_jti, link_token, link_exp, report_status)


def read_signature(who: Principal, batch_id: str) -> tuple[SignatureRow, OutboxMessage | None]:
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)
        row = s.scalar(scoped(SignatureRow, who).where(SignatureRow.batch_id == batch_id))
        if row is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} is not signed")
        msg = None
        if who.role is not Role.BUYER:
            msg = s.scalar(select(OutboxMessage).where(OutboxMessage.batch_id == batch_id)
                           .order_by(OutboxMessage.created_at.desc()))
        return row, msg


def signature_model(row: SignatureRow) -> Signature:
    return Signature(algorithm=row.algorithm, public_key=row.public_key,
                     fingerprint=row.fingerprint, value=row.value,
                     covers=SignatureCovers.model_validate_json(row.covers_json),
                     signed_at=row.signed_at)


def resend(who: Principal, batch_id: str, buyer_email: str | None) -> OutboxMessage:
    _require_owner(who)
    with WriteSession.begin() as s:
        get_or_404(s, Batch, batch_id, who)
        msg = s.scalar(select(OutboxMessage).where(OutboxMessage.batch_id == batch_id)
                       .order_by(OutboxMessage.created_at.desc()))
        if msg is None:
            raise DomainError("NOT_FOUND", f"no message for batch {batch_id}: it is not signed")
        if buyer_email:
            msg.to_address = buyer_email
        if msg.status != "sent":
            msg.status = "queued"
        message_id = msg.message_id
    return notify.deliver(message_id)


# ---- amendments ---------------------------------------------------------------------------

def add_amendment(batch_id: str, who: Principal, password: str, kind: str, reason: str,
                  details: dict[str, Any], ip: str = "unknown") -> Amendment:
    _require_owner(who)
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)
    reauth(who, password, ip)
    key = _unlock(who, password)
    with WriteSession.begin() as s:
        b = get_or_404(s, Batch, batch_id, who)
        if b.status not in ("signed", "amended"):
            raise DomainError("BAD_TRANSITION", "only a signed batch takes amendments; "
                              "before signing, reopen and correct it instead",
                              {"status": b.status})
        seq = s.scalar(select(func.count()).select_from(Amendment)
                       .where(Amendment.batch_id == batch_id))
        last = s.scalar(select(Amendment).where(Amendment.batch_id == batch_id)
                        .order_by(Amendment.seq.desc()))
        record = {
            "amendment_id": f"AM-{batch_id}-{seq + 1:03d}", "batch_id": batch_id, "seq": seq,
            "lot_id": b.lot_id, "kind": kind, "reason": reason, "details": details,
            "created_by": who.user_id, "created_at": utc_now_ms(),
            "prev_hash": last.record_hash if last else b.chain_tip,
        }
        try:
            text = canonical(record)
        except CanonicalError as exc:
            raise DomainError("BAD_SHAPE", f"amendment details cannot be hashed: {exc}") from exc
        h = canonical_sha256(record)
        am = Amendment(amendment_id=record["amendment_id"], unit_id=b.unit_id, batch_id=batch_id,
                       seq=seq, record_json=text.decode("utf-8"), record_hash=h,
                       signature=sign_bytes(key, amendment_message(h, b.chain_tip, b.lot_id)),
                       fingerprint=fingerprint(public_key_raw(key)),
                       created_at=record["created_at"])
        s.add(am)
        if b.status == "signed":
            transition(b, "amended")
            b.status = "amended"
        s.flush()
        return am


def list_amendments(who: Principal, batch_id: str) -> list[Amendment]:
    with SessionLocal() as s:
        get_or_404(s, Batch, batch_id, who)
        return list(s.scalars(scoped(Amendment, who).where(Amendment.batch_id == batch_id)
                              .order_by(Amendment.seq)))


def amendment_dict(am: Amendment) -> dict[str, Any]:
    return {"amendment_id": am.amendment_id, "batch_id": am.batch_id, "seq": am.seq,
            "record": json.loads(am.record_json), "record_hash": am.record_hash,
            "signature": am.signature, "fingerprint": am.fingerprint, "created_at": am.created_at}
