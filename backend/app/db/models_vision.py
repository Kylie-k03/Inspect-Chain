"""Vision tables. Owner: P1.

  setup_samples     good photos used to build a product's memory bank
  vision_models     one row per trained model (memory bank on disk), with its calibrations
  scored_scans      every scored item; "pending" ones wait for the operator's decision and
                    block batch completion

Scores and thresholds are TEXT six-decimal strings (db/base.py rule).
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

SAMPLE_STATUSES = ("active", "removed")


class SetupSample(Base):
    __tablename__ = "setup_samples"
    __table_args__ = (CheckConstraint(f"status IN {SAMPLE_STATUSES}", name="status"),)

    sample_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.product_id"), index=True)
    image_sha256: Mapped[str] = mapped_column(String(64))  # bytes as received
    path: Mapped[str] = mapped_column(Text)  # relative to DATA_DIR
    status: Mapped[str] = mapped_column(String(10), default="active")
    kept: Mapped[bool] = mapped_column(default=False)  # owner reviewed a flag and kept it
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(24))


class VisionModel(Base):
    """A memory bank plus its calibration. thresholds_json holds the LATEST Thresholds;
    history_json every calibration (oldest first), for before/after comparisons."""

    __tablename__ = "vision_models"
    __table_args__ = (
        Index("uq_vision_models_one_current", "product_id", unique=True, sqlite_where=text("is_current = 1")),
    )

    model_version: Mapped[str] = mapped_column(String(40), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("products.product_id"), index=True)
    path: Mapped[str] = mapped_column(Text)  # bank folder, relative to DATA_DIR
    settings_json: Mapped[str] = mapped_column(Text)
    sample_ids_json: Mapped[str] = mapped_column(Text)
    thresholds_json: Mapped[str | None] = mapped_column(Text)
    history_json: Mapped[str] = mapped_column(Text, default="[]")
    is_current: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[str] = mapped_column(String(24))


APPROVAL_KINDS = ("add_sample", "new_model")
APPROVAL_STATUSES = ("pending", "approved", "rejected")


class Approval(Base):
    """Something that would change the model, waiting for the owner (P1 Task 8b).

    add_sample  a scanned item an operator judged GOOD although the detector was unsure or
                failed: proposed as a new good sample (payload: serial_id, image_sha256, path)
    new_model   enough new samples were approved: rebuild the model. payload: before / after
                thresholds; the candidate model is built but becomes current only on approval
    """

    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(f"kind IN {APPROVAL_KINDS}", name="kind"),
        CheckConstraint(f"status IN {APPROVAL_STATUSES}", name="status"),
        Index("ix_approvals_unit_status", "unit_id", "status"),
    )

    approval_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"))
    product_id: Mapped[str] = mapped_column(ForeignKey("products.product_id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    source: Mapped[str | None] = mapped_column(String(64), unique=True)  # e.g. the serial_id: one proposal per scan
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(24))
    decided_by: Mapped[str | None] = mapped_column(String(64))
    decided_at: Mapped[str | None] = mapped_column(String(24))
    note: Mapped[str | None] = mapped_column(Text)


SCAN_STATUSES = ("pending", "recorded")


class ScoredScan(Base):
    """One scored item (P1 Task 7). "pending" until the operator's decision is appended to the
    chain (PASS items are appended at once); then "recorded" with the record hash. Kept after
    recording so retries of the scan or the decision return the same answer."""

    __tablename__ = "scored_scans"
    __table_args__ = (
        CheckConstraint(f"status IN {SCAN_STATUSES}", name="status"),
        UniqueConstraint("batch_id", "seq", name="uq_scored_scans_batch_seq"),
        Index("ix_scored_scans_batch_status", "batch_id", "status"),
    )

    serial_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    unit_id: Mapped[str] = mapped_column(ForeignKey("units.unit_id"), index=True)
    batch_id: Mapped[str] = mapped_column(ForeignKey("batches.batch_id"))
    seq: Mapped[int] = mapped_column(Integer)  # 1-based scan number in the batch
    operator_id: Mapped[str] = mapped_column(String(64))
    idem_key: Mapped[str] = mapped_column(String(128), unique=True)  # of POST /scans
    status: Mapped[str] = mapped_column(String(10), default="pending")

    ai_verdict: Mapped[str] = mapped_column(String(8))  # from the batch's pinned thresholds
    score: Mapped[str] = mapped_column(Text)
    severity_pct: Mapped[str] = mapped_column(Text)  # summed region area, % of ROI
    model_version: Mapped[str] = mapped_column(String(128))
    image_sha256_full: Mapped[str] = mapped_column(String(64))  # representative frame
    image_sha256_inference_input: Mapped[str] = mapped_column(String(64))
    frames_json: Mapped[str] = mapped_column(Text)  # every frame's full-resolution hash
    detection_json: Mapped[str] = mapped_column(Text)  # DetectionResult as scored
    camera_id: Mapped[str] = mapped_column(String(200))
    second_opinion: Mapped[str | None] = mapped_column(String(8))  # saved BEFORE the verdict is shown
    response_json: Mapped[str] = mapped_column(Text)  # ScanResponse, returned again on retry

    # Task 9: an earlier scan in the batch that was sent the SAME photo (a frame hash repeats);
    # the lot card read from the photo (null = not visible / unreadable, never guessed)
    duplicate_of: Mapped[str | None] = mapped_column(String(64))
    lot_card_code: Mapped[str | None] = mapped_column(String(100))
    lot_card_match: Mapped[bool | None] = mapped_column()

    record_hash: Mapped[str | None] = mapped_column(String(64))
    decision_idem_key: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[str] = mapped_column(String(24))
    decided_at: Mapped[str | None] = mapped_column(String(24))
