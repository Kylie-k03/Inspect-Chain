"""agents/stub.py, reached through the package with USE_STUBS_AGENTS=true (R-3)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from sqlalchemy import event

from backend.app import agents
from backend.app.agents import stub
from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.db.session import engine, write_engine
from backend.app.schemas.batch_review import BatchReview

BANNED = ("verified", "certified", "immutable", "defect-free", "guaranteed", "fraud-proof")


@pytest.fixture(autouse=True)
def use_agents_stub(monkeypatch):
    monkeypatch.setattr(get_settings(), "USE_STUBS_AGENTS", True)


def test_reachable_through_the_package():
    r = agents.review("B-014")
    assert isinstance(r, BatchReview) and r.batch_id == "B-014" and r.source == "stub"


def test_the_flag_switches_between_stub_and_real(monkeypatch):
    from backend.app.core.switch import module_name
    from backend.app.services.trust.testing import ensure_tables

    ensure_tables()
    assert module_name("agents") == "backend.app.agents.stub"
    monkeypatch.setattr(get_settings(), "USE_STUBS_AGENTS", False)
    assert module_name("agents") == "backend.app.agents.impl"
    with pytest.raises(DomainError) as e:  # the real agent reads the database: unknown batch
        agents.review("B-NOT-THERE")
    assert e.value.code.value == "NOT_FOUND"


def test_review_is_fixed_and_deterministic():
    assert agents.review("B-1").model_dump() == agents.review("B-1").model_dump()
    assert agents.review("B-1").model_dump(exclude={"batch_id"}) == \
        agents.review("B-2").model_dump(exclude={"batch_id"})


def test_stub_never_suggests_ready():
    r = agents.review("B-1")
    assert r.recommendation == r.dispatch_decision == "hold" and r.agent_recommendation is None


def test_summary_states_no_numbers_and_says_it_is_a_stub():
    r = agents.review("B-1")
    assert r.summary.startswith("STUB") and r.findings == []
    assert not re.search(r"\d", r.summary)


def test_no_banned_wording():
    text = agents.review("B-1").model_dump_json().lower()
    assert not [w for w in BANNED if w in text]


def test_review_does_not_touch_the_database():
    queries: list[str] = []

    def count(conn, cursor, statement, *args):
        queries.append(statement)

    for eng in (engine, write_engine):
        event.listen(eng, "before_cursor_execute", count)
    try:
        agents.review("B-1")
    finally:
        for eng in (engine, write_engine):
            event.remove(eng, "before_cursor_execute", count)
    assert queries == []


def test_stub_imports_no_signing_db_or_network_code():
    tree = ast.parse(Path(stub.__file__).read_text(encoding="utf-8"))
    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    bad = [m for m in mods if "signing" in m or "signoff" in m or "db" in m.split(".")
           or m.split(".")[0] in ("httpx", "requests", "urllib", "socket")]
    assert not bad


@pytest.mark.parametrize("bad", ["", "../x", "B 1", None, 7])
def test_bad_batch_ids_are_refused(bad):
    with pytest.raises(DomainError) as e:
        agents.review(bad)
    assert e.value.code.value == "BAD_SHAPE"
