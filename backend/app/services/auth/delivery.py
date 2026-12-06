"""Sending one-time codes by email and SMS (C-059). Owner: P2.

  email  SMTP_URL / SMTP_FROM (the same mail settings as the buyer message), HTML + text
  sms    SMS_PROVIDER = "twilio" (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM)
                      | "webhook" (POST {"to", "message"} to SMS_WEBHOOK_URL, bearer SMS_WEBHOOK_TOKEN)

Development fallback: when a channel has no provider and OTP_DEV_FALLBACK is on, the code is
written to the server log (logger "inspect_chain.dev_otp") and kept in DEV_OUTBOX for tests.
It is NEVER used when APP_ENV=prod: there a missing provider raises OTP_DELIVERY_FAILED, and no
code is ever logged. Codes are never logged by the real providers either.
"""

from __future__ import annotations

import base64
import html
import json
import logging
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage

from ...config import get_settings
from ...core.errors import DomainError

log = logging.getLogger("inspect_chain.dev_otp")

PURPOSE_TEXT = {
    "register_email": "confirm the email address for your new factory account",
    "register_mobile": "confirm the mobile number for your new factory account",
    "login": "finish signing in",
    "reset": "reset your password",
}


@dataclass
class DevMessage:
    channel: str
    destination: str
    purpose: str
    code: str


DEV_OUTBOX: list[DevMessage] = []  # development / tests only; never filled when APP_ENV=prod


def provider_for(channel: str) -> str | None:
    s = get_settings()
    if channel == "email":
        return "smtp" if s.SMTP_URL else None
    if s.SMS_PROVIDER == "twilio" and s.TWILIO_ACCOUNT_SID and s.TWILIO_AUTH_TOKEN and s.TWILIO_FROM:
        return "twilio"
    if s.SMS_PROVIDER == "webhook" and s.SMS_WEBHOOK_URL:
        return "webhook"
    return None


def dev_fallback_allowed() -> bool:
    s = get_settings()
    return s.OTP_DEV_FALLBACK and s.APP_ENV != "prod"


def ensure_available(channel: str) -> None:
    """Refuse up front (before anything is stored) when a code could not be delivered."""
    if provider_for(channel) is None and not dev_fallback_allowed():
        what = "email (set SMTP_URL)" if channel == "email" else "SMS (set SMS_PROVIDER and its credentials)"
        raise DomainError("OTP_DELIVERY_FAILED", f"verification codes cannot be sent by {what}",
                          {"channel": channel})


# ---- templates ------------------------------------------------------------------------------

def email_message(to: str, code: str, purpose: str, ttl_min: int) -> EmailMessage:
    why = PURPOSE_TEXT[purpose]
    subject = f"Inspect Chain verification code: {code}"
    text = (f"Your Inspect Chain code is {code}\n\n"
            f"Enter it to {why}. It expires in {ttl_min} minutes and works once.\n\n"
            "If you did not ask for this code, ignore this email: nothing changes without it.\n"
            "Inspect Chain never asks for this code by phone or chat.")
    spaced = " ".join(code)
    body = f"""<!doctype html><html><body style="margin:0;background:#f5f6f8;font-family:Segoe UI,Roboto,Arial,sans-serif;color:#18202e">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f5f6f8;padding:24px 0"><tr><td align="center">
<table role="presentation" width="480" cellpadding="0" cellspacing="0" style="max-width:480px;background:#ffffff;border:1px solid #d8dde6;border-radius:10px">
<tr><td style="padding:20px 24px;border-bottom:1px solid #d8dde6"><strong style="font-size:16px;color:#1e4f8a">Inspect Chain</strong>
<span style="color:#5a6474;font-size:13px"> &middot; factory inspection records</span></td></tr>
<tr><td style="padding:24px">
<p style="margin:0 0 12px;font-size:15px">Enter this code to {html.escape(why)}:</p>
<p style="margin:0 0 16px;font:700 30px/1.2 Consolas,Menlo,monospace;letter-spacing:6px;color:#18202e">{html.escape(spaced)}</p>
<p style="margin:0 0 8px;font-size:13px;color:#5a6474">It expires in {ttl_min} minutes and works once.</p>
<p style="margin:0;font-size:13px;color:#5a6474">If you did not ask for this code, ignore this email: nothing changes without it.
Inspect Chain never asks for this code by phone or chat.</p>
</td></tr></table></td></tr></table></body></html>"""
    s = get_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.SMTP_FROM, to, subject
    msg.set_content(text)
    msg.add_alternative(body, subtype="html")
    return msg


def sms_text(code: str, purpose: str, ttl_min: int) -> str:
    return f"Inspect Chain code {code} to {PURPOSE_TEXT[purpose]}. Expires in {ttl_min} min. Do not share it."


# ---- providers (tests replace these) --------------------------------------------------------

def _send_email(msg: EmailMessage) -> None:
    from ..trust.notify import smtp_send_message

    smtp_send_message(get_settings().SMTP_URL, msg)


def _send_twilio(to: str, text: str) -> None:
    s = get_settings()
    url = f"https://api.twilio.com/2010-04-01/Accounts/{urllib.parse.quote(s.TWILIO_ACCOUNT_SID)}/Messages.json"
    data = urllib.parse.urlencode({"To": to, "From": s.TWILIO_FROM, "Body": text}).encode()
    auth = base64.b64encode(f"{s.TWILIO_ACCOUNT_SID}:{s.TWILIO_AUTH_TOKEN}".encode()).decode()
    req = urllib.request.Request(url, data=data, headers={"Authorization": f"Basic {auth}"})
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - fixed https host
        if r.status >= 300:
            raise RuntimeError(f"Twilio answered {r.status}")


def _send_webhook(to: str, text: str) -> None:
    s = get_settings()
    headers = {"Content-Type": "application/json"}
    if s.SMS_WEBHOOK_TOKEN:
        headers["Authorization"] = f"Bearer {s.SMS_WEBHOOK_TOKEN}"
    req = urllib.request.Request(s.SMS_WEBHOOK_URL, data=json.dumps({"to": to, "message": text}).encode(),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - configured by the operator
        if r.status >= 300:
            raise RuntimeError(f"SMS webhook answered {r.status}")


def send_code(channel: str, destination: str, code: str, purpose: str) -> bool:
    """Deliver one code. Returns True when it went to the development log instead of a real
    provider. Raises OTP_DELIVERY_FAILED when it could not be sent (message never has the code)."""
    ttl_min = max(1, get_settings().OTP_TTL_SECONDS // 60)
    provider = provider_for(channel)
    if provider is None:
        if not dev_fallback_allowed():
            ensure_available(channel)  # raises
        DEV_OUTBOX.append(DevMessage(channel, destination, purpose, code))
        log.warning("DEV ONLY (no %s provider set up): %s code for %s is %s",
                    channel, purpose, destination, code)
        return True
    try:
        if provider == "smtp":
            _send_email(email_message(destination, code, purpose, ttl_min))
        elif provider == "twilio":
            _send_twilio(destination, sms_text(code, purpose, ttl_min))
        else:
            _send_webhook(destination, sms_text(code, purpose, ttl_min))
    except Exception as exc:  # noqa: BLE001 - reported without the code
        logging.getLogger("inspect_chain").error("%s delivery failed: %s", channel, type(exc).__name__)
        raise DomainError("OTP_DELIVERY_FAILED", f"the {channel} code could not be sent: try again shortly",
                          {"channel": channel}) from exc
    return False
