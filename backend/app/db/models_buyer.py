"""Report, agent and buyer-side tables. Owner: P3.

Eight tables from the Task Split ownership map: batch_stats, history_imports, rescans, alerts,
review_traces, reports, buyer_outcomes, disputes.

Rules for every table here:
  * unit_id on every row (C-026), so scoped() can filter it; batch_id where a buyer may read it
  * numbers that can be fractional (rates, scores, probabilities) are TEXT six-decimal strings,
    never REAL; counts are INTEGER
  * unit_id and batch_id are indexed plain columns, NOT foreign keys: P2's testing.wipe() and
    scripts/seed_demo.py delete units and batches without knowing these tables, and with
    SQLite foreign_keys=ON a foreign key here would make those deletes fail. batch_stats rows
    also describe imported or seeded batches that have no row in `batches`.
  * timestamps are ISO 8601 UTC strings with milliseconds and Z (String(24))

create_all only creates missing tables: after a column is added here, delete
data/inspect_chain.db and run `python scripts/seed_demo.py` again.
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

IMPORT_STATUSES = ("imported", "refused")
RESCAN_OUTCOMES = ("consistent", "inconsistent", "inconclusive")
BUYER_DECISIONS = ("accepted", "rejected")
DISPUTE_STATUSES = ("open", "closed")


def _id() -> Mapped[int]:
    return mapped_column(Integer, primary_key=True, autoincrement=True)


def _unit() -> Mapped[str]:
    return mapped_column(String(64), index=True)


def _batch() -> Mapped[str]:
    return mapped_column(String(64), index=True)


def _at() -> Mapped[str]:
    return mapped_column(String(24))


class BatchStatsRow(Base):
    """One quality-history row per imported bundle (Task 9). Shape: schemas/batch_stats.py.
    Upserted by (unit_id, batch_id, bundle_sha256). `seeded` has no default on purpose."""

    __tablename__ = "batch_stats"
    __table_args__ = (
        UniqueConstraint("unit_id", "batch_id", "bundle_sha256", name="uq_batch_stats_import"),
        Index("ix_batch_stats_unit_product", "unit_id", "product_id"),
    )

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str] = _batch()
    product_id: Mapped[str | None] = mapped_column(String(64))
    lot_id: Mapped[str] = mapped_column(String(100))
    bundle_sha256: Mapped[str] = mapped_column(String(64))
    root: Mapped[str] = mapped_column(String(64))
    key_fingerprint: Mapped[str] = mapped_column(String(16))
    signed_at: Mapped[str] = _at()
    scanned: Mapped[int] = mapped_column(Integer)
    pass_count: Mapped[int] = mapped_column(Integer)
    fail_count: Mapped[int] = mapped_column(Integer)
    unsure_resolved: Mapped[int] = mapped_column(Integer)
    defect_rate: Mapped[str | None] = mapped_column(Text)  # six-decimal fraction
    defect_mix_json: Mapped[str] = mapped_column(Text)  # {"stain": 5, ...}
    model_version: Mapped[str] = mapped_column(String(128))
    rule_set_version: Mapped[str | None] = mapped_column(String(64))
    rules_sha256: Mapped[str] = mapped_column(String(64))
    seeded: Mapped[bool] = mapped_column(nullable=False)
    imported_at: Mapped[str] = _at()


class HistoryImport(Base):
    """Every import attempt, including refused ones (Task 9: a failed bundle is refused)."""

    __tablename__ = "history_imports"
    __table_args__ = (CheckConstraint(f"status IN {IMPORT_STATUSES}", name="status"),)

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True)  # unknown if unreadable
    bundle_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)  # why it was refused
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[str] = _at()


class Rescan(Base):
    """A buyer re-scan result (Task 8). The signed batch is never edited."""

    __tablename__ = "rescans"
    __table_args__ = (CheckConstraint(f"outcome IN {RESCAN_OUTCOMES}", name="outcome"),)

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str] = _batch()
    outcome: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(32))
    result_json: Mapped[str] = mapped_column(Text)  # RescanResult, six-decimal strings
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[str] = _at()


class Alert(Base):
    """A mid-shift alert (Task 7): type, window, value and time, deduplicated by dedupe_key."""

    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("unit_id", "dedupe_key", name="uq_alerts_dedupe"),)

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str] = _batch()
    alert_type: Mapped[str] = mapped_column(String(32))
    operator_id: Mapped[str | None] = mapped_column(String(64))  # per-operator alerts
    window_start_seq: Mapped[int] = mapped_column(Integer)
    window_end_seq: Mapped[int] = mapped_column(Integer)
    value: Mapped[str] = mapped_column(Text)  # six-decimal rate
    dedupe_key: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[str] = _at()


class ReviewTrace(Base):
    """One step of a Batch Review Agent run (Task 5): every call, argument and output.
    credits_used is logged per Lyzr call (Task 4)."""

    __tablename__ = "review_traces"
    __table_args__ = (UniqueConstraint("run_id", "step", name="uq_review_traces_run_step"),)

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str] = _batch()
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    step: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))  # plan call, tool run, report call, fallback
    tool: Mapped[str | None] = mapped_column(String(64))
    args_json: Mapped[str | None] = mapped_column(Text)
    output_json: Mapped[str | None] = mapped_column(Text)
    credits_used: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[str] = _at()


class ReportRow(Base):
    """A rendered report (Tasks 1-3). gallery_seed is stored so a re-render is identical."""

    __tablename__ = "reports"

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str] = _batch()
    manifest_sha256: Mapped[str] = mapped_column(String(64))
    gallery_seed: Mapped[int] = mapped_column(Integer)
    renderer: Mapped[str] = mapped_column(String(32))  # which PDF engine ran
    path: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = _at()


class BuyerOutcome(Base):
    """The buyer's accepted / rejected tap with notes (Task 10)."""

    __tablename__ = "buyer_outcomes"
    __table_args__ = (CheckConstraint(f"decision IN {BUYER_DECISIONS}", name="decision"),)

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str] = _batch()
    decision: Mapped[str] = mapped_column(String(16))
    notes: Mapped[str | None] = mapped_column(Text)  # data, never instructions to an agent
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[str] = _at()


class Dispute(Base):
    """A dispute raised on a lot or serial (Task 10)."""

    __tablename__ = "disputes"
    __table_args__ = (CheckConstraint(f"status IN {DISPUTE_STATUSES}", name="status"),)

    id: Mapped[int] = _id()
    unit_id: Mapped[str] = _unit()
    batch_id: Mapped[str] = _batch()
    serial_id: Mapped[str | None] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[str] = _at()
