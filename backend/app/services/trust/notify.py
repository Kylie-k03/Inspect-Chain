"""Buyer message at sign-off: the root hash and key fingerprint. Owner: P2. P2 Task 8.

The message row is written in the signing transaction (so a signed batch always has its
message), and sent only after commit. Delivery never touches the signature:
  no recipient       -> "no_recipient"    (the owner copies the text from the dashboard)
  SMTP not set       -> "not_configured"  (same)
  send failed        -> "failed", attempts + 1, last_error; retry with POST /batches/{id}/notify
  sent               -> "sent"
Wording follows the project rules: tamper-evident, Records Intact; never "verified".
"""

from __future__ import annotations

import smtplib
import ssl
import uuid
from email.message import EmailMessage
from urllib.parse import unquote, urlparse

from sqlalchemy.orm import Session

from ...config import get_settings
from ...db.models_core import Batch, OutboxMessage
from ...db.session import WriteSession
from ...schemas.common import utc_now_ms
from .keys import format_fingerprint


def compose(batch: Batch, root: str, fingerprint: str, signed_at: str,
            link_url: str | None) -> tuple[str, str]:
    subject = f"Signed inspection record: batch {batch.batch_id}, lot {batch.lot_id}"
    lines = [
        f"Batch {batch.batch_id} (lot {batch.lot_id}) was signed by the unit owner at {signed_at} UTC.",
        f"Items inspected: {batch.record_count} of {batch.size}.",
        "",
        "Keep this message. When you check the signed bundle, the verifier page must show the",
        "same two values. If either differs, the records were changed after sign-off.",
        "",
        f"  Batch root hash:      {root}",
        f"  Owner key fingerprint: {format_fingerprint(fingerprint)}",
        "",
    ]
    if link_url:
        lines += ["Open the report, the verifier and the re-scan screen with this link",
                  "(it works for this batch only and expires):", f"  {link_url}", ""]
    lines += ["The records are tamper-evident: any later edit breaks the hash chain or this root.",
              "This message is not a certification of the goods."]
    return subject, "\n".join(lines)


def queue(s: Session, batch: Batch, to_address: str | None, subject: str, body: str) -> OutboxMessage:
    msg = OutboxMessage(message_id=f"MSG-{uuid.uuid4().hex[:16]}", unit_id=batch.unit_id,
                        batch_id=batch.batch_id, to_address=to_address, subject=subject,
                        body=body, status="queued", attempts=0, created_at=utc_now_ms())
    s.add(msg)
    return msg


def _send_smtp(url: str, sender: str, to: str, subject: str, body: str) -> None:
    """Tests replace this. smtp:// uses STARTTLS when the server offers it; smtps:// is TLS."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    msg.set_content(body)
    smtp_send_message(url, msg)


def smtp_send_message(url: str, msg: EmailMessage) -> None:
    """Send a ready message through SMTP_URL (also used for verification codes)."""
    u = urlparse(url)
    context = ssl.create_default_context()
    if u.scheme == "smtps":
        server = smtplib.SMTP_SSL(u.hostname, u.port or 465, context=context, timeout=15)
    else:
        server = smtplib.SMTP(u.hostname, u.port or 587, timeout=15)
    with server:
        if u.scheme == "smtp" and server.has_extn("starttls"):
            server.starttls(context=context)
        if u.username:
            server.login(unquote(u.username), unquote(u.password or ""))
        server.send_message(msg)


def deliver(message_id: str) -> OutboxMessage:
    """Try to send one message now. Never raises for delivery problems."""
    settings = get_settings()
    with WriteSession.begin() as s:
        msg = s.get(OutboxMessage, message_id)
        if msg.status == "sent":
            return msg
        if not msg.to_address:
            msg.status = "no_recipient"
            return msg
        if not settings.SMTP_URL:
            msg.status = "not_configured"
            return msg
        to, subject, body = msg.to_address, msg.subject, msg.body

    error = None
    try:  # outside any transaction: a slow mail server never holds the database lock
        _send_smtp(settings.SMTP_URL, settings.SMTP_FROM, to, subject, body)
    except Exception as exc:  # noqa: BLE001 - any delivery failure is recorded, never raised
        error = f"{type(exc).__name__}: {exc}"

    with WriteSession.begin() as s:
        msg = s.get(OutboxMessage, message_id)
        msg.attempts += 1
        if error is None:
            msg.status, msg.sent_at, msg.last_error = "sent", utc_now_ms(), None
        else:
            msg.status, msg.last_error = "failed", error[:500]
        return msg
