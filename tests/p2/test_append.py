"""Concurrency-safe, idempotent chain append. P2 Task 3."""

from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from backend.app.core.errors import DomainError
from backend.app.db.models_core import Batch, Scan
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.schemas.common import GENESIS_HASH
from backend.app.services.trust import append as append_mod
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record, records_for_batch
from backend.app.services.trust.canonical import canonical, sha256_hex
from backend.app.services.trust.hashchain import verify
from tests.fixtures import draft, drafts

TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


@pytest.fixture(autouse=True)
def clean_db():
    testing.wipe()
    testing.make_open_batch("B-014")
    yield
    testing.wipe()


def _batch(batch_id: str = "B-014") -> Batch:
    with SessionLocal() as s:
        return s.get(Batch, batch_id)


def _scan_count(batch_id: str = "B-014") -> int:
    with SessionLocal() as s:
        return s.query(Scan).filter(Scan.batch_id == batch_id).count()


def _code(exc_info) -> str:
    return exc_info.value.code.value


# ---- basic behaviour --------------------------------------------------------------------

def test_first_record_links_to_genesis_and_gets_server_time():
    h = append_record("B-014", draft(), "idem-0001")
    [rec] = records_for_batch("B-014")
    assert rec["prev_record_hash"] == GENESIS_HASH
    assert TS.fullmatch(rec["timestamp"])
    assert h == _batch().chain_tip


def test_stored_text_is_exactly_what_was_hashed():
    h = append_record("B-014", draft(), "idem-0001")
    with SessionLocal() as s:
        row = s.query(Scan).one()
    assert sha256_hex(row.record_json.encode("utf-8")) == h
    assert row.record_json.encode("utf-8") == canonical(records_for_batch("B-014")[0])


def test_sequential_appends_form_a_valid_chain():
    hashes = [append_record("B-014", d, f"idem-{i:04d}") for i, d in enumerate(drafts(10))]
    recs = records_for_batch("B-014")
    res = verify(recs)
    assert res.ok and res.tip == hashes[-1] == _batch().chain_tip
    assert _batch().record_count == 10


def test_draft_may_not_set_timestamp_or_link():
    with pytest.raises(ValidationError):
        append_record("B-014", draft(prev_record_hash=GENESIS_HASH), "idem-0001")


def test_float_is_refused_before_anything_is_written():
    with pytest.raises(ValidationError):
        append_record("B-014", draft(detector_score=0.3125), "idem-0001")
    assert _scan_count() == 0


def test_record_batch_must_match():
    with pytest.raises(DomainError) as e:
        append_record("B-014", draft(batch_id="B-999"), "idem-0001")
    assert _code(e) == "BAD_SHAPE"


def test_unknown_batch_is_not_found():
    with pytest.raises(DomainError) as e:
        append_record("B-404", draft(batch_id="B-404"), "idem-0001")
    assert _code(e) == "NOT_FOUND"


# ---- idempotency ------------------------------------------------------------------------

def test_retry_returns_same_hash_and_no_new_row():
    h1 = append_record("B-014", draft(), "idem-0001")
    h2 = append_record("B-014", draft(), "idem-0001")
    assert h1 == h2 and _scan_count() == 1 and _batch().record_count == 1


def test_same_key_different_record_is_duplicate_request():
    append_record("B-014", draft(), "idem-0001")
    with pytest.raises(DomainError) as e:
        append_record("B-014", draft(final_verdict="fail"), "idem-0001")
    assert _code(e) == "DUPLICATE_REQUEST" and _scan_count() == 1


def test_same_serial_with_a_new_key_is_refused():
    append_record("B-014", draft(), "idem-0001")
    with pytest.raises(DomainError) as e:
        append_record("B-014", draft(), "idem-0002")
    assert _code(e) == "DUPLICATE_REQUEST" and _scan_count() == 1


def test_retry_after_lock_still_returns_the_original_hash():
    """A client that timed out may retry after the owner completed the batch."""
    h = append_record("B-014", draft(), "idem-0001")
    testing.set_batch_status("B-014", "complete")
    assert append_record("B-014", draft(), "idem-0001") == h


# ---- locked batches ---------------------------------------------------------------------

@pytest.mark.parametrize("status", ["complete", "signed", "amended"])
def test_non_open_batch_refuses_appends(status):
    testing.set_batch_status("B-014", status)
    with pytest.raises(DomainError) as e:
        append_record("B-014", draft(), "idem-0001")
    assert _code(e) == "BATCH_LOCKED" and _scan_count() == 0


# ---- atomicity --------------------------------------------------------------------------

def test_failure_after_insert_rolls_back_row_and_tip(monkeypatch):
    first = append_record("B-014", drafts(2)[0], "idem-0001")

    def boom(session, scan):
        raise RuntimeError("crash between insert and commit")

    monkeypatch.setattr(append_mod, "_before_commit", boom)
    with pytest.raises(RuntimeError):
        append_record("B-014", drafts(2)[1], "idem-0002")
    assert _scan_count() == 1
    assert _batch().chain_tip == first and _batch().record_count == 1

    monkeypatch.undo()
    append_record("B-014", drafts(2)[1], "idem-0002")
    assert verify(records_for_batch("B-014")).ok


def test_database_refuses_a_fork():
    append_record("B-014", draft(), "idem-0001")
    with SessionLocal() as s:
        row = s.query(Scan).one()
    with pytest.raises(IntegrityError):
        with WriteSession.begin() as s:
            s.add(Scan(unit_id=row.unit_id, batch_id="B-014", seq=1, record_hash="f" * 64,
                       prev_record_hash=row.prev_record_hash, record_json="{}",
                       idem_key="idem-fork", draft_sha256="0" * 64, serial_id="FORK",
                       operator_id="op1", timestamp=row.timestamp, ai_verdict="pass",
                       final_verdict="pass"))


# ---- concurrency ------------------------------------------------------------------------

def test_twenty_concurrent_appends_make_one_valid_chain():
    items = drafts(20)
    start = threading.Barrier(len(items))

    def worker(i):
        start.wait()  # release all threads at once
        return append_record("B-014", items[i], f"idem-c{i:04d}")

    with ThreadPoolExecutor(max_workers=len(items)) as pool:
        hashes = list(pool.map(worker, range(len(items))))

    recs = records_for_batch("B-014")
    res = verify(recs)
    assert res.ok, res.reason
    assert len(recs) == 20 and len(set(hashes)) == 20
    assert res.tip == _batch().chain_tip and _batch().record_count == 20
    assert {r["serial_id"] for r in recs} == {d["serial_id"] for d in items}
    with SessionLocal() as s:
        assert sorted(s.scalars(Scan.__table__.select().with_only_columns(Scan.seq))) == list(range(20))


def test_concurrent_retries_of_one_request_insert_once():
    start = threading.Barrier(10)

    def worker(_):
        start.wait()
        return append_record("B-014", draft(), "idem-same")

    with ThreadPoolExecutor(max_workers=10) as pool:
        hashes = set(pool.map(worker, range(10)))
    assert len(hashes) == 1 and _scan_count() == 1


def test_two_batches_in_parallel_stay_separate():
    testing.make_open_batch("B-015")
    a, b = drafts(10, "B-014"), drafts(10, "B-015")
    jobs = [("B-014", d, f"a-{i:04d}") for i, d in enumerate(a)] + \
           [("B-015", d, f"b-{i:04d}") for i, d in enumerate(b)]
    with ThreadPoolExecutor(max_workers=20) as pool:
        list(pool.map(lambda j: append_record(*j), jobs))
    for batch_id in ("B-014", "B-015"):
        recs = records_for_batch(batch_id)
        assert len(recs) == 10 and verify(recs).ok
        assert recs[0]["prev_record_hash"] == GENESIS_HASH
