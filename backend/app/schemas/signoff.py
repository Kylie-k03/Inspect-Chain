"""Sign-off, notification and amendment shapes. Owner: P2. P2 Task 8."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .auth import BuyerLinkOut
from .bundle import Signature

Email = Annotated[str, StringConstraints(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=320)]


class PasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=200)


class KeyOut(BaseModel):
    unit_id: str
    owner_user_id: str
    public_key: str
    fingerprint: str  # "3F9A12C08B7D44E1"
    fingerprint_display: str  # "3F9A 12C0 8B7D 44E1"
    created_at: str


class SignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=200)  # re-entered at signing
    buyer_email: Email | None = None  # receives the root hash, fingerprint and a magic link
    buyer_label: str | None = Field(default=None, max_length=200)


class NotificationOut(BaseModel):
    message_id: str
    status: Literal["queued", "sent", "failed", "not_configured", "no_recipient"]
    to_address: str | None
    subject: str
    body: str  # always available, so the owner can copy it when email is not set up
    attempts: int
    last_error: str | None
    sent_at: str | None


class SignOffOut(BaseModel):
    batch_id: str
    status: Literal["signed"]
    signature: Signature
    notification: NotificationOut
    buyer_link: BuyerLinkOut | None  # its token is shown here once
    report: str  # outcome of report.build() after signing (never undoes the signature)


class SignatureOut(BaseModel):
    batch_id: str
    signature: Signature
    report_manifest: dict[str, Any]  # exactly what covers.manifest hashes
    notification: NotificationOut | None  # owners and operators only


class NotifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_email: Email | None = None  # set or replace the recipient before retrying


AmendmentKind = Literal["correction", "note", "dispute", "rescan_result"]


class AmendmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=200)
    kind: AmendmentKind
    reason: str = Field(min_length=3, max_length=2000)
    details: dict[str, Any] = Field(default_factory=dict)  # hashed: no floats (six-decimal strings)


class AmendmentOut(BaseModel):
    amendment_id: str
    batch_id: str
    seq: int
    record: dict[str, Any]  # the hashed amendment record
    record_hash: str
    signature: str
    fingerprint: str
    created_at: str
