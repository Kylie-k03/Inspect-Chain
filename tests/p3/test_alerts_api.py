"""api/alerts.py (P3 Task 7): GET /batches/{batch_id}/alerts.

Owner only: operators and buyers get 403 from the role guard, another unit's owner gets 404.
Works on open batches (mid-shift). Uses P2's `world` (units A and B, a token per role).
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import delete, event, func, select

from backend.app.db.models_buyer import Alert
from backend.app.db.session import SessionLocal, WriteSession, write_engine
from backend.app.services.trust.append import append_record
from backend.app.services.trust.testing import ensure_tables
from tests.fixtures import draft, sha
from tests.p2.conftest import clock, world  # noqa: F401  (P2's fixtures, used read-only)

BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
PATH = "/batches/{}/alerts"
OPEN = "B-A-OPEN"  # open batch of unit A (P2 world)


@pytest.fixture(autouse=True)
def no_alerts():
    ensure_tables()
    with WriteSession.begin() as s:
        s.execute(delete(Alert))


def _get(w, who, batch_id="B-A"):
    return w.client.get(PATH.format(batch_id), headers=w.auth(who) if who else {})


def _scan_open_batch(n: int = 30, fails=(3, 11, 19)) -> None:
    """n scans on the open batch, mid-shift; the given positions are final FAILs."""
    for i in range(n):
        fail = i in fails
        append_record(OPEN, draft(batch_id=OPEN, serial_id=f"BAO-{i:04d}", operator_id=f"op{i % 3 + 1}",
                                  image_sha256_full=sha(f"bao-{i}"), ai_verdict="fail" if fail else "pass",
                                  final_verdict="fail" if fail else "pass",
                                  defect_type="stain" if fail else None), f"idem-bao-{i}")


def _rows() -> int:
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(Alert))


# ---- owner ------------------------------------------------------------------------------

def test_owner_gets_an_empty_list_for_a_small_batch(world):  # noqa: F811
    r = _get(world, "A_owner")  # B-A has one record: below the window
    assert r.status_code == 200 and r.json() == []


def test_owner_gets_alerts_on_an_open_batch_mid_shift(world):  # noqa: F811
    _scan_open_batch()
    r = _get(world, "A_owner", OPEN)
    assert r.status_code == 200, r.text
    assert r.json() == [{
        "alert_type": "defect_rate", "operator_id": None, "window_start_seq": 0, "window_end_seq": 29,
        "value": "0.100000", "detail": "Final FAIL rate was 10.0% over scans 0-29.",
        "created_at": r.json()[0]["created_at"]}]


def test_a_second_request_returns_the_same_list_and_writes_nothing(world):  # noqa: F811
    _scan_open_batch()
    first = _get(world, "A_owner", OPEN).json()
    assert _rows() == 1
    writes: list[str] = []

    def count(conn, cursor, statement, *args):
        writes.append(statement)

    event.listen(write_engine, "before_cursor_execute", count)
    try:
        second = _get(world, "A_owner", OPEN).json()
    finally:
        event.remove(write_engine, "before_cursor_execute", count)
    assert second == first and _rows() == 1
    assert not [w for w in writes if w.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]


# ---- refusals -----------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["A_operator", "A_buyer"])
def test_other_roles_get_403(world, who):  # noqa: F811
    r = _get(world, who)
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"


def test_another_units_owner_gets_404(world):  # noqa: F811
    for batch_id in ("B-A", OPEN):
        r = _get(world, "B_owner", batch_id)
        assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("who", ["B_operator", "B_buyer"])
def test_another_units_operator_and_buyer_never_see_data(world, who):  # noqa: F811
    _scan_open_batch()
    r = _get(world, who, OPEN)
    assert r.status_code in (403, 404) and "defect_rate" not in r.text


def test_refused_callers_store_no_alerts(world):  # noqa: F811
    _scan_open_batch()
    for who in ("A_operator", "A_buyer", "B_owner"):
        _get(world, who, OPEN)
    assert _rows() == 0


def test_unknown_batch_gets_404(world):  # noqa: F811
    assert _get(world, "A_owner", "B-NOPE").status_code == 404


def test_no_token_gets_401(world):  # noqa: F811
    assert _get(world, None).status_code == 401


# ---- response rules -------------------------------------------------------------------------

def test_responses_are_no_store(world):  # noqa: F811
    for who in ("A_owner", "A_operator"):
        r = _get(world, who)
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"


def test_no_banned_words_in_the_response(world):  # noqa: F811
    _scan_open_batch()
    assert not BANNED.search(_get(world, "A_owner", OPEN).text)
