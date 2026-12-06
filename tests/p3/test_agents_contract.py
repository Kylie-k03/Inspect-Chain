"""Agents contract (Section 3.3): the SAME tests for the stub and the real review agent.

Calls go through the package with USE_STUBS_AGENTS flipped. The real run is skipped until
backend/app/agents/impl.py exists. It runs on the seeded batch B-014.
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path

import pytest

from backend.app import agents
from backend.app.config import get_settings
from backend.app.core.switch import module_name
from backend.app.schemas.batch_review import BatchReview

ROOT = Path(__file__).resolve().parents[2]
SEEDED_BATCH = "B-014"
BANNED = ("verified", "certified", "immutable", "defect-free", "guaranteed", "fraud-proof")


@pytest.fixture(params=["stub", "real"])
def impl(request, monkeypatch, tmp_path) -> str:
    use_stub = request.param == "stub"
    name = module_name("agents", use_stub)
    try:
        importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            pytest.skip(f"{name} has not shipped yet")
        raise
    monkeypatch.setattr(get_settings(), "USE_STUBS_AGENTS", use_stub)
    if not use_stub:
        spec = importlib.util.spec_from_file_location("seed_demo_p3a", ROOT / "scripts" / "seed_demo.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.main(out_dir=tmp_path, load_db=True)
    return request.param


def test_review_returns_a_batch_review_for_the_requested_batch(impl):
    r = agents.review(SEEDED_BATCH)
    assert isinstance(r, BatchReview) and r.batch_id == SEEDED_BATCH
    BatchReview.model_validate(r.model_dump())


def test_dispatch_decision_is_what_is_shown(impl):
    r = agents.review(SEEDED_BATCH)
    assert r.recommendation == r.dispatch_decision


def test_review_has_no_floats_and_no_banned_wording(impl):
    r = agents.review(SEEDED_BATCH)
    dumped = r.model_dump(mode="json")
    stack = [dumped]
    while stack:
        o = stack.pop()
        assert not isinstance(o, float)
        stack.extend(o.values() if isinstance(o, dict) else o if isinstance(o, list) else [])
    text = r.model_dump_json().lower()
    assert not [w for w in BANNED if w in text]
