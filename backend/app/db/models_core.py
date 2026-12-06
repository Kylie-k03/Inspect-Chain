"""Core tables. Owner: P2.

Task 3 adds units, products (minimal), batches and scans. Task 4 adds users, login attempts
and buyer links. Task 5 adds the product ROI and capture config, batch pinning and the
rule_sets table. Task 6 adds rule-set confirmations and limit samples. Task 8 adds signing
keys, signatures, the outbox and amendments. create_all only creates missing tables: after a column is added here, delete the
dev database file (data/inspect_chain.db) and re-seed.

Hashed numbers (scores, thresholds, percentages) are TEXT columns with six-decimal strings.
"""

from __future__ import annotations

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

BATCH_STATUSES = ("open", "complete", "signed", "amended")


class Unit(Base):
    """Tenant root. Every other row carries unit_id."""

    __tablename__ = "units"

    unit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    owner_key_fingerprint: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[str] = mapped_column(String(24))


USER_ROLES = ("owner", "operator")


class User(Base):
    """Owners log in with a password, operators with a PIN. Buyers are not users: they get a
    batch-bound magic link (BuyerLink). Names are unique within a unit."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("unit_id", "name", name="uq_users_unit_name"),
        CheckConstraint(f"role IN {USER_ROLES}", name="role"),
    )

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(100))
    secret_hash: Mapped[str] = mapped_column(Text)  # Argon2 of the password (owner) or PIN
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[str] = mapped_column(String(24))


class LoginAttempt(Base):
    """Every login attempt, for lockout (per unit+name and per client address)."""

    __tablename__ = "login_attempts"
    __table_args__ = (
        Index("ix_login_attempts_who", "unit_id", "name", "at"),
        Index("ix_login_attempts_ip", "ip", "at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    unit_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    ip: Mapped[str] = mapped_column(String(64))
    at: Mapped[int] = mapped_column(Integer)  # epoch seconds
    success: Mapped[bool] = mapped_column(default=False)


# ---- factory accounts (registration, two-factor login, password recovery) ------------------
# New tables only: existing databases gain them through create_all, no re-seed needed.


class FactoryProfile(Base):
    """What a factory owner registered. One per unit created through POST /auth/register;
    units created by the seed script have none (their name is units.name)."""

    __tablename__ = "factory_profiles"

    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), primary_key=True)
    address: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(24))


class UserAccount(Base):
    """Login identity of a registered owner: globally unique username, email and mobile, each
    verified by a one-time code. token_version invalidates every session at once (password
    reset). Users without a row (operators, seeded owners) keep the unit + name login."""

    __tablename__ = "user_accounts"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    username: Mapped[str] = mapped_column(String(32), unique=True)  # lower case
    email: Mapped[str] = mapped_column(String(254), unique=True)  # lower case
    mobile: Mapped[str] = mapped_column(String(20), unique=True)  # E.164, e.g. +919876543210
    full_name: Mapped[str] = mapped_column(String(200))
    email_verified_at: Mapped[str] = mapped_column(String(24))
    mobile_verified_at: Mapped[str] = mapped_column(String(24))
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    password_changed_at: Mapped[str | None] = mapped_column(String(24))


class PendingRegistration(Base):
    """A sign-up waiting for its email and mobile codes. Nothing exists in units/users until
    both are verified. A newer sign-up with the same username, email or mobile replaces an
    unverified one (an unverified claim holds nothing)."""

    __tablename__ = "pending_registrations"

    registration_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    factory_name: Mapped[str] = mapped_column(String(200))
    full_name: Mapped[str] = mapped_column(String(200))
    username: Mapped[str] = mapped_column(String(32), index=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    mobile: Mapped[str] = mapped_column(String(20), index=True)
    password_hash: Mapped[str] = mapped_column(Text)  # Argon2id, never the password
    address: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(64))
    email_verified_at: Mapped[str | None] = mapped_column(String(24))
    mobile_verified_at: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[str] = mapped_column(String(24))
    expires_at: Mapped[int] = mapped_column(Integer)  # epoch seconds
    unit_id: Mapped[str | None] = mapped_column(String(64))  # set when activated


OTP_PURPOSES = ("register_email", "register_mobile", "login", "reset")
OTP_CHANNELS = ("email", "sms")


class OtpChallenge(Base):
    """One one-time code in flight. Only an HMAC of the code is stored. subject_id is the
    registration_id (register_*) or the user_id (login, reset); a password-reset request for
    an unknown account gets a challenge with subject_id None that can never succeed."""

    __tablename__ = "otp_challenges"
    __table_args__ = (
        CheckConstraint(f"purpose IN {OTP_PURPOSES}", name="purpose"),
        CheckConstraint(f"channel IN {OTP_CHANNELS}", name="channel"),
        Index("ix_otp_challenges_destination", "destination", "created_at"),
    )

    challenge_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(8))
    destination: Mapped[str] = mapped_column(String(254))
    subject_id: Mapped[str | None] = mapped_column(String(64))
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[int] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sends: Mapped[int] = mapped_column(Integer, default=1)
    last_sent_at: Mapped[int] = mapped_column(Integer)
    remember_me: Mapped[bool] = mapped_column(default=False)
    consumed_at: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(Integer)


class RevokedToken(Base):
    """Session tokens ended by POST /auth/logout, kept until they would have expired."""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[int] = mapped_column(Integer)


class AuthEvent(Base):
    """Rate-limit ledger for unauthenticated actions (sign-ups, code sends, recovery)."""

    __tablename__ = "auth_events"
    __table_args__ = (Index("ix_auth_events_kind_key", "kind", "key", "at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32))
    key: Mapped[str] = mapped_column(String(254))
    at: Mapped[int] = mapped_column(Integer)


class BuyerLink(Base):
    """A magic link for one buyer and ONE batch. The token's jti must exist here and not be
    revoked, so the owner can withdraw a link before it expires."""

    __tablename__ = "buyer_links"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("batches.batch_id"), index=True)
    buyer_label: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.user_id"))
    created_at: Mapped[str] = mapped_column(String(24))
    expires_at: Mapped[int] = mapped_column(Integer)  # epoch seconds
    revoked: Mapped[bool] = mapped_column(default=False)


class Product(Base):
    """Product profile. The ROI stays editable until the product's first scan (or an explicit
    lock); after that severity percentages would change meaning, so edits are refused."""

    __tablename__ = "products"

    product_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    roi_json: Mapped[str | None] = mapped_column(Text)  # canonical RoiTemplate
    roi_locked: Mapped[bool] = mapped_column(default=False)  # explicit lock by the owner
    glare_baseline_pct: Mapped[str | None] = mapped_column(Text)
    detection_limit_pct: Mapped[str | None] = mapped_column(Text)
    capture_config_json: Mapped[str | None] = mapped_column(Text)  # keys defined by P1
    camera_profile_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(24))


RULE_SET_STATUSES = ("draft", "active", "retired")


class RuleSetRow(Base):
    """A versioned, hashed buyer rule set. At most one is active per product. Task 6 adds the
    rules API and per-rule owner confirmation; batches pin the active one at creation."""

    __tablename__ = "rule_sets"
    __table_args__ = (
        UniqueConstraint("product_id", "version", name="uq_rule_sets_product_version"),
        CheckConstraint(f"status IN {RULE_SET_STATUSES}", name="status"),
        Index("uq_rule_sets_one_active", "product_id", unique=True,
              sqlite_where=text("status = 'active'")),
    )

    rule_set_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.product_id"), index=True)
    version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="draft")
    rule_set_json: Mapped[str] = mapped_column(Text)  # canonical RuleSet, never edited
    sha256: Mapped[str] = mapped_column(String(64))  # sha256(canonical(RuleSet))
    # Owner confirmations: JSON list of defect types. Workflow state, NOT part of the hash.
    confirmed_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[str] = mapped_column(String(24))
    activated_at: Mapped[str | None] = mapped_column(String(24))


LIMIT_SAMPLE_KINDS = ("worst_acceptable", "least_unacceptable")


class LimitSample(Base):
    """A physical boundary item for one defect type, scored by the detector. The latest upload per
    (product, defect type, kind) replaces the previous one. It is stale when the product's
    current model_version differs from the one it was scored with."""

    __tablename__ = "limit_samples"
    __table_args__ = (
        UniqueConstraint("product_id", "defect_type", "kind", name="uq_limit_samples_slot"),
        CheckConstraint(f"kind IN {LIMIT_SAMPLE_KINDS}", name="kind"),
    )

    limit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.product_id"), index=True)
    defect_type: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(24))
    image_sha256: Mapped[str] = mapped_column(String(64))
    score: Mapped[str] = mapped_column(Text)  # six-decimal string
    area_pct: Mapped[str] = mapped_column(Text)  # % of ROI, six-decimal string
    model_version: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[str] = mapped_column(String(24))


class Batch(Base):
    """A batch pins its rule set, model version and thresholds at creation (Task 5).
    chain_tip is the hash of the last appended record (None while empty)."""

    __tablename__ = "batches"
    __table_args__ = (
        CheckConstraint(f"status IN {BATCH_STATUSES}", name="status"),
        CheckConstraint("size >= 0", name="size_non_negative"),
    )

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.product_id"), index=True)
    lot_id: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="open")

    chain_tip: Mapped[str | None] = mapped_column(String(64))
    record_count: Mapped[int] = mapped_column(Integer, default=0)

    # Pinned at creation: copies, never references. TEXT, never REAL.
    model_version: Mapped[str | None] = mapped_column(String(128))
    threshold_pass: Mapped[str | None] = mapped_column(Text)
    threshold_unsure: Mapped[str | None] = mapped_column(Text)
    threshold_status: Mapped[str | None] = mapped_column(String(16))
    rule_set_id: Mapped[str | None] = mapped_column(ForeignKey("rule_sets.rule_set_id"))
    rule_set_version: Mapped[str | None] = mapped_column(String(64))
    rules_sha256: Mapped[str | None] = mapped_column(String(64))
    roi_json: Mapped[str | None] = mapped_column(Text)
    buyer_limits_json: Mapped[str | None] = mapped_column(Text)

    seeded: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str] = mapped_column(String(24))
    completed_at: Mapped[str | None] = mapped_column(String(24))
    signed_at: Mapped[str | None] = mapped_column(String(24))


class SigningKey(Base):
    """The unit's Ed25519 signing key (one per unit, so the fingerprint stays the same across
    batches). The private key lives in <DATA_DIR>/keys/<unit_id>.pem, encrypted with the
    password of the owner who created it; only the public half is stored here."""

    __tablename__ = "signing_keys"

    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), primary_key=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"))
    public_key: Mapped[str] = mapped_column(String(64))  # raw 32 bytes, hex
    fingerprint: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[str] = mapped_column(String(24))


class SignatureRow(Base):
    """The owner's signature over a batch. manifest_json is the exact report manifest that was
    hashed into covers.manifest, so the bundle can ship it unchanged."""

    __tablename__ = "signatures"

    batch_id: Mapped[str] = mapped_column(ForeignKey("batches.batch_id"), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    algorithm: Mapped[str] = mapped_column(String(16), default="ed25519")
    public_key: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(16))
    value: Mapped[str] = mapped_column(String(128))  # raw 64-byte signature, hex
    covers_json: Mapped[str] = mapped_column(Text)  # canonical SignatureCovers
    manifest_json: Mapped[str] = mapped_column(Text)  # canonical report manifest
    signed_by: Mapped[str] = mapped_column(String(64))
    signed_at: Mapped[str] = mapped_column(String(24))


OUTBOX_STATUSES = ("queued", "sent", "failed", "not_configured", "no_recipient")


class OutboxMessage(Base):
    """Messages to buyers. Written in the signing transaction, sent after commit, retried on
    demand. A failed send never touches the signature."""

    __tablename__ = "outbox"
    __table_args__ = (CheckConstraint(f"status IN {OUTBOX_STATUSES}", name="status"),)

    message_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("batches.batch_id"), index=True)
    to_address: Mapped[str | None] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(24))
    sent_at: Mapped[str | None] = mapped_column(String(24))


class Amendment(Base):
    """A labelled, signed change after sign-off. Amendments form their own small chain that
    starts at the batch root; the signed records are never edited."""

    __tablename__ = "amendments"
    __table_args__ = (UniqueConstraint("batch_id", "seq", name="uq_amendments_batch_seq"),)

    amendment_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("batches.batch_id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    record_json: Mapped[str] = mapped_column(Text)  # canonical amendment record (hashed)
    record_hash: Mapped[str] = mapped_column(String(64))
    signature: Mapped[str] = mapped_column(String(128))  # over canonical({amendment, batch_root, lot})
    fingerprint: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[str] = mapped_column(String(24))


class Scan(Base):
    """One evidence record in a batch chain.

    record_json is the exact canonical JSON text that was hashed. Verification and export
    read it back verbatim; the other columns are copies for querying only.
    """

    __tablename__ = "scans"
    __table_args__ = (
        UniqueConstraint("batch_id", "seq", name="uq_scans_batch_seq"),
        UniqueConstraint("batch_id", "serial_id", name="uq_scans_batch_serial"),
        # Two records can never claim the same predecessor: a fork is impossible in the DB.
        UniqueConstraint("batch_id", "prev_record_hash", name="uq_scans_batch_prev"),
        Index("ix_scans_batch_operator", "batch_id", "operator_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("batches.batch_id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)  # 0-based position in the chain

    record_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prev_record_hash: Mapped[str] = mapped_column(String(64))
    record_json: Mapped[str] = mapped_column(Text)

    idem_key: Mapped[str] = mapped_column(String(128), unique=True)
    draft_sha256: Mapped[str] = mapped_column(String(64))  # what the caller sent, for retries

    # Query copies (never hashed from these)
    serial_id: Mapped[str] = mapped_column(String(64))
    operator_id: Mapped[str] = mapped_column(String(64))
    timestamp: Mapped[str] = mapped_column(String(24))
    ai_verdict: Mapped[str] = mapped_column(String(8))
    final_verdict: Mapped[str] = mapped_column(String(8))
