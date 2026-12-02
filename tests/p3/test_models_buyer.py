"""db/models_buyer.py: the eight P3 tables load, carry unit_id, keep numbers exact and never
block P2's own deletes."""

from __future__ import annotations

import pytest
from sqlalchemy import Float, Numeric, delete, inspect, select
from sqlalchemy.exc import IntegrityError

from backend.app.core.rbac import Principal, Role, scoped
from backend.app.db import models_buyer as mb
from backend.app.db.base import import_models, init_db
from backend.app.db.session import SessionLocal, WriteSession, engine
from backend.app.services.trust import testing

TABLES = {"batch_stats", "history_imports", "rescans", "alerts", "review_traces", "reports",
          "buyer_outcomes", "disputes"}
MODELS = [mb.BatchStatsRow, mb.HistoryImport, mb.Rescan, mb.Alert, mb.ReviewTrace, mb.ReportRow,
          mb.BuyerOutcome, mb.Dispute]
T = "2026-11-26T09:00:00.000Z"
H = "a" * 64


@pytest.fixture(autouse=True)
def clean():
    init_db(engine)

    def wipe_p3():
        with WriteSession.begin() as s:
            for m in MODELS:
                s.execute(delete(m))

    wipe_p3()
    yield
    wipe_p3()


def _stats(**over) -> mb.BatchStatsRow:
    base = dict(unit_id="U-A", batch_id="B-1", product_id="P-A", lot_id="LOT-1",
                bundle_sha256=H, root=H, key_fingerprint="3F9A12C08B7D44E1", signed_at=T,
                scanned=100, pass_count=90, fail_count=10, unsure_resolved=7,
                defect_rate="0.100000", defect_mix_json='{"stain":5}', model_version="pm-3",
                rule_set_version="v3", rules_sha256=H, seeded=True, imported_at=T)
    base.update(over)
    return mb.BatchStatsRow(**base)


def _alert(**over) -> mb.Alert:
    base = dict(unit_id="U-A", batch_id="B-1", alert_type="override_rate", operator_id="op3",
                window_start_seq=0, window_end_seq=19, value="0.400000",
                dedupe_key="B-1:override_rate:op3", created_at=T)
    base.update(over)
    return mb.Alert(**base)


# ---- structure -----------------------------------------------------------------------------

def test_base_loads_models_buyer():
    assert "backend.app.db.models_buyer" in import_models()


def test_all_eight_spec_tables_are_created():
    assert {m.__tablename__ for m in MODELS} == TABLES
    assert TABLES <= set(inspect(engine).get_table_names())


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__tablename__)
def test_every_table_has_unit_id_and_batch_id(model):
    cols = model.__table__.c
    assert "unit_id" in cols and not cols["unit_id"].nullable
    assert "batch_id" in cols


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__tablename__)
def test_no_real_or_float_columns(model):
    bad = [c.name for c in model.__table__.c if isinstance(c.type, (Float, Numeric))]
    assert not bad


def test_fractional_numbers_are_text_columns():
    from sqlalchemy import Text
    for model, col in ((mb.BatchStatsRow, "defect_rate"), (mb.Alert, "value")):
        assert isinstance(model.__table__.c[col].type, Text), (model.__tablename__, col)


@pytest.mark.parametrize("model", MODELS, ids=lambda m: m.__tablename__)
def test_no_foreign_keys_that_could_block_p2_deletes(model):
    assert not model.__table__.foreign_keys


# ---- values --------------------------------------------------------------------------------

def test_six_decimal_strings_round_trip_exactly():
    with WriteSession.begin() as s:
        s.add(_stats(defect_rate="0.312500"))
        s.add(_alert(value="0.100000"))
    with SessionLocal() as s:
        assert s.scalars(select(mb.BatchStatsRow.defect_rate)).one() == "0.312500"
        assert s.scalars(select(mb.Alert.value)).one() == "0.100000"


def test_batch_stats_refuses_a_row_without_the_seeded_flag():
    with pytest.raises(IntegrityError):
        with WriteSession.begin() as s:
            s.add(_stats(seeded=None))


def test_batch_stats_upsert_key_refuses_a_duplicate_import():
    with WriteSession.begin() as s:
        s.add(_stats())
    with pytest.raises(IntegrityError):
        with WriteSession.begin() as s:
            s.add(_stats())


def test_alert_dedupe_key_is_unique_per_unit():
    with WriteSession.begin() as s:
        s.add(_alert())
        s.add(_alert(unit_id="U-B"))  # another unit may use the same key
    with pytest.raises(IntegrityError):
        with WriteSession.begin() as s:
            s.add(_alert())


@pytest.mark.parametrize("row", [
    lambda: mb.Rescan(unit_id="U-A", batch_id="B-1", outcome="proven", reason=None,
                      result_json="{}", created_by="buyer:x", created_at=T),
    lambda: mb.BuyerOutcome(unit_id="U-A", batch_id="B-1", decision="maybe", notes=None,
                            created_by="buyer:x", created_at=T),
    lambda: mb.Dispute(unit_id="U-A", batch_id="B-1", serial_id=None, description="d",
                       status="pending", created_by="u", created_at=T),
    lambda: mb.HistoryImport(unit_id="U-A", batch_id="B-1", bundle_sha256=H, status="ok",
                             reason=None, created_by="u", created_at=T),
])
def test_status_columns_refuse_unknown_values(row):
    with pytest.raises(IntegrityError):
        with WriteSession.begin() as s:
            s.add(row())


# ---- tenancy and coexistence with P2 -------------------------------------------------------

def test_scoped_filters_by_unit_and_by_the_buyers_batch():
    with WriteSession.begin() as s:
        s.add_all([_alert(), _alert(batch_id="B-2", dedupe_key="k2"),
                   _alert(unit_id="U-B", dedupe_key="k3")])
    owner_a = Principal(role=Role.OWNER, unit_id="U-A", user_id="o")
    buyer_a = Principal(role=Role.BUYER, unit_id="U-A", batch_id="B-1", jti="j")
    with SessionLocal() as s:
        assert {a.batch_id for a in s.scalars(scoped(mb.Alert, owner_a))} == {"B-1", "B-2"}
        assert [a.batch_id for a in s.scalars(scoped(mb.Alert, buyer_a))] == ["B-1"]


def test_p2_wipe_still_works_with_p3_rows_present():
    testing.make_open_batch("B-P3-WIPE", unit_id="U-A", product_id="P-A")
    with WriteSession.begin() as s:
        s.add(_alert(batch_id="B-P3-WIPE"))
    testing.wipe()  # deletes batches and units; must not be blocked by P3 rows
