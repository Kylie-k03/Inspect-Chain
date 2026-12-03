"""api/review.py (P3 Task 5): POST /batches/{id}/review and GET /batches/{id}/review/traces.

Owner only: operators and buyers get 403 from the role guard, another unit's owner gets 404,
open batches 409. Uses P2's `world` (units A and B, a token per role); Lyzr is a fake or off
(tests/p3/conftest.py blocks the real network).
"""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import delete

from backend.app.agents import lyzr_client as lc
from backend.app.config import get_settings
from backend.app.db.models_buyer import ReviewTrace
from backend.app.db.session import WriteSession
from backend.app.services.trust.testing import ensure_tables as testing_tables
from tests.p2.conftest import clock, world  # noqa: F401  (P2's fixtures, used read-only)

BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
BID = "B-A"  # signed batch of unit A with one record (P2 world)
ROUTES = [("POST", "/batches/{}/review"), ("GET", "/batches/{}/review/traces")]


@pytest.fixture(autouse=True)
def real_agents(monkeypatch, tmp_path):
    s = get_settings()
    monkeypatch.setattr(s, "USE_STUBS_AGENTS", False)
    monkeypatch.setattr(s, "DATA_DIR", tmp_path / "data")
    testing_tables()
    with WriteSession.begin() as ws:
        ws.execute(delete(ReviewTrace))


def _call(w, who, method, path, batch_id=BID):
    return w.client.request(method, path.format(batch_id), headers=w.auth(who) if who else {})


class FakeLyzr:
    def __init__(self):
        self.calls = []

    def __call__(self, agent_id, system, message, *, timeout):
        task = "plan" if '"task": "plan"' in message else "report"
        self.calls.append(task)
        step = {"tool": "override_stats", "serial_id": "", "limit": "", "why": "overrides"}
        body = {"steps": [step], "summary": "", "findings": [], "recommendation": ""} if task == "plan" \
            else {"steps": [], "summary": "Batch reviewed: dispatch is on hold.", "findings": [],
                  "recommendation": "hold"}
        return lc.LyzrReply(text=json.dumps(body), credits=None)


@pytest.fixture
def lyzr_on(monkeypatch):
    s = get_settings()
    for name, value in {"LYZR_API_KEY": "test-key-api-0001", "LYZR_BASE_URL": "https://lyzr.invalid",
                        "LYZR_AGENT_ID_REVIEW": "ag-review"}.items():
        monkeypatch.setattr(s, name, value)
    fake = FakeLyzr()
    monkeypatch.setattr(lc, "lyzr_chat", fake)
    return fake


# ---- owner ------------------------------------------------------------------------------

def test_owner_gets_a_review(world):  # noqa: F811
    r = _call(world, "A_owner", "POST", "/batches/{}/review")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["batch_id"] == BID and body["source"] == "template"  # Lyzr off: template
    assert body["recommendation"] == body["dispatch_decision"]


def test_owner_reads_the_traces_of_the_latest_run(world):  # noqa: F811
    assert _call(world, "A_owner", "GET", "/batches/{}/review/traces").json() == []
    _call(world, "A_owner", "POST", "/batches/{}/review")
    steps = _call(world, "A_owner", "GET", "/batches/{}/review/traces").json()
    assert [s["kind"] for s in steps] == ["facts", "plan_call", "rule_check", "fallback", "result"]
    assert steps[0]["tool"] == "batch_summary" and steps[0]["output"]["batch_id"] == BID
    assert [s["step"] for s in steps] == list(range(len(steps))) and len({s["run_id"] for s in steps}) == 1


def test_the_second_request_uses_the_cache(world, lyzr_on):  # noqa: F811
    first = _call(world, "A_owner", "POST", "/batches/{}/review")
    assert first.status_code == 200 and first.json()["source"] == "lyzr"
    assert lyzr_on.calls == ["plan", "report"]
    second = _call(world, "A_owner", "POST", "/batches/{}/review")
    assert second.json() == first.json() and lyzr_on.calls == ["plan", "report"]


# ---- refusals -----------------------------------------------------------------------------

@pytest.mark.parametrize("method, path", ROUTES)
@pytest.mark.parametrize("who", ["A_operator", "A_buyer"])
def test_other_roles_get_403(world, who, method, path):  # noqa: F811
    r = _call(world, who, method, path)
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize("method, path", ROUTES)
def test_another_units_owner_gets_404(world, method, path):  # noqa: F811
    r = _call(world, "B_owner", method, path)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("method, path", ROUTES)
@pytest.mark.parametrize("who", ["B_operator", "B_buyer"])
def test_another_units_operator_and_buyer_never_see_data(world, who, method, path):  # noqa: F811
    r = _call(world, who, method, path)
    assert r.status_code in (403, 404) and BID not in r.text.replace(f"batch {BID}", "")


@pytest.mark.parametrize("method, path", ROUTES)
def test_unknown_batch_gets_404(world, method, path):  # noqa: F811
    assert _call(world, "A_owner", method, path, "B-NOPE").status_code == 404


@pytest.mark.parametrize("method, path", ROUTES)
def test_open_batch_gets_409(world, method, path):  # noqa: F811
    r = _call(world, "A_owner", method, path, "B-A-OPEN")
    assert r.status_code == 409 and r.json()["error"]["code"] == "BAD_TRANSITION"


@pytest.mark.parametrize("method, path", ROUTES)
def test_no_token_gets_401(world, method, path):  # noqa: F811
    assert _call(world, None, method, path).status_code == 401


def test_other_roles_trigger_no_review(world, lyzr_on):  # noqa: F811
    for who in ("A_operator", "A_buyer", "B_owner"):
        _call(world, who, "POST", "/batches/{}/review")
    assert lyzr_on.calls == []
    assert _call(world, "A_owner", "GET", "/batches/{}/review/traces").json() == []


# ---- response rules -------------------------------------------------------------------------

def test_responses_are_no_store(world):  # noqa: F811
    for method, path in ROUTES:
        for who in ("A_owner", "A_operator"):
            r = _call(world, who, method, path)
            assert r.headers["cache-control"] == "no-store"
            assert r.headers["x-content-type-options"] == "nosniff"


def test_no_banned_words_in_the_review_or_traces(world):  # noqa: F811
    review = _call(world, "A_owner", "POST", "/batches/{}/review").text
    traces = _call(world, "A_owner", "GET", "/batches/{}/review/traces").text
    assert not BANNED.search(review) and not BANNED.search(traces)
