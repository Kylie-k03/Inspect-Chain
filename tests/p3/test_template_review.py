"""agents/template_review.py (P3 Task 5): the fixed rule script and the template fallback.

Spec Task 5 step 5: plant five issues in test batches and compare with a fixed rule script.
Each issue is planted alone, all five together, and in a clean batch with none, plus cases just
below each threshold. B-014 (seeded) must give the 40% operator and the duplicates every time.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from sqlalchemy import update

from backend.app.agents import template_review as tr
from backend.app.agents.lyzr_client import _TEMPLATES, invented_numbers
from backend.app.db.models_core import Batch
from backend.app.db.session import WriteSession
from backend.app.schemas.batch_review import BatchReview
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from tests.fixtures import draft, sha

ROOT = Path(__file__).resolve().parents[2]
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
FIVE = {"HIGH_OVERRIDE_RATE", "DUPLICATE_IMAGES", "LOW_LIGHTING", "LOT_CARD_PROBLEMS",
        "SECOND_OPINION_DISAGREEMENT"}


@pytest.fixture(scope="module")
def b014(tmp_path_factory) -> str:
    spec = importlib.util.spec_from_file_location("seed_demo_tr", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(out_dir=tmp_path_factory.mktemp("seed"), load_db=True)
    return "B-014"


# ---- planting -----------------------------------------------------------------------------

def AI_FAIL(op):
    return {"operator_id": op, "ai_verdict": "fail", "final_verdict": "fail", "defect_type": "stain"}


def OVERRIDDEN(op):
    return {"operator_id": op, "ai_verdict": "fail", "final_verdict": "pass",
            "human_override": {"operator_id": op, "decision": "pass", "reason": "looked fine"}}


def CLEAN(op="op1"):
    return {"operator_id": op}


def plant_override(rate_of_5=2, op="op7"):
    return [OVERRIDDEN(op)] * rate_of_5 + [AI_FAIL(op)] * (5 - rate_of_5)


def plant_duplicates():
    return [{"operator_id": "op1", "image_sha256_full": sha("same-photo")}] * 2


def plant_low_lighting(n=5):
    return [{"operator_id": "op1", "lighting_score": "0.600000"}] * n


def plant_lot_cards():
    return [{"operator_id": "op1", "lot_card_match": None}, {"operator_id": "op1", "lot_card_match": False}]


def plant_second_opinion(n=2):
    return [{**AI_FAIL("op4"), "second_opinion": "pass"}] * n + [{**CLEAN("op4"), "second_opinion": "pass"}]


def _batch(bid: str, items: list[dict]) -> str:
    """A complete batch of the planted items plus clean filler (default op1, good lighting)."""
    records = items + [CLEAN()] * 6
    testing.make_open_batch(bid, unit_id="U-TR", product_id="P-TR", size=len(records))
    for i, r in enumerate(records):
        fields = {"image_sha256_full": sha(f"{bid}-{i}"), **r}
        append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-{i:04d}", model_version="pm-test",
                                 **fields), f"idem-{bid}-{i}")
    with WriteSession.begin() as s:
        s.execute(update(Batch).where(Batch.batch_id == bid).values(
            status="complete", buyer_limits_json='{"max_defect_rate":"0.900000","min_coverage":"0.100000"}'))
    return bid


def codes(bid: str) -> set[str]:
    return {f.code for f in tr.rule_findings(tr.run_rule_tools(bid))}


# ---- the five planted issues ----------------------------------------------------------------

@pytest.mark.parametrize("name, items, code", [
    ("OVR", plant_override(), "HIGH_OVERRIDE_RATE"),
    ("DUP", plant_duplicates(), "DUPLICATE_IMAGES"),
    ("LIGHT", plant_low_lighting(), "LOW_LIGHTING"),
    ("LOT", plant_lot_cards(), "LOT_CARD_PROBLEMS"),
    ("SECOND", plant_second_opinion(), "SECOND_OPINION_DISAGREEMENT"),
])
def test_each_planted_issue_alone_is_found_and_nothing_else(name, items, code):
    assert codes(_batch(f"B-TR-{name}", items)) == {code}


def test_all_five_planted_together_are_all_found():
    items = plant_override() + plant_duplicates() + plant_low_lighting() + plant_lot_cards() \
        + plant_second_opinion()
    assert codes(_batch("B-TR-ALL", items)) == FIVE


def test_a_clean_batch_has_no_findings():
    assert codes(_batch("B-TR-CLEAN", [])) == set()


@pytest.mark.parametrize("name, items", [
    ("OVR-LOWRATE", plant_override(rate_of_5=1)),  # 20% < 30%
    ("OVR-FEWCALLS", [OVERRIDDEN("op8")] * 3 + [AI_FAIL("op8")]),  # 75% but only 4 AI FAIL calls
    ("LIGHT-FEW", plant_low_lighting(n=4)),  # 4 < 5 low-lighting scans
    ("SECOND-ONE", plant_second_opinion(n=1)),  # 1 < 2 disagreements
])
def test_just_below_each_threshold_is_not_a_finding(name, items):
    assert codes(_batch(f"B-TR-{name}", items)) == set()


def test_exactly_at_the_override_threshold_is_a_finding():
    items = [OVERRIDDEN("op9")] * 3 + [AI_FAIL("op9")] * 7  # 3 of 10 = 30%
    assert "HIGH_OVERRIDE_RATE" in codes(_batch("B-TR-OVR-30", items))


# ---- seeded B-014 ---------------------------------------------------------------------------

def test_b014_finds_op3_at_40_percent_and_the_duplicates_every_time(b014):
    for _ in range(3):  # deterministic: same answer every run
        review = tr.template_review(b014)
        by_code = {f.code: f for f in review.findings}
        assert "op3 changed 2 of 5 AI FAIL calls to PASS (40.0%)" in by_code["HIGH_OVERRIDE_RATE"].detail
        assert "3 scan(s) reuse a photo" in by_code["DUPLICATE_IMAGES"].detail
        assert "B014-0003 = B014-0093" in by_code["DUPLICATE_IMAGES"].detail


def test_b014_finds_all_five_planted_seed_issues(b014):
    assert codes(b014) == FIVE


def test_b014_template_review_shape(b014):
    review = tr.template_review(b014)
    assert isinstance(review, BatchReview) and review.source == "template"
    assert review.dispatch_decision == review.recommendation == "hold" and review.agent_recommendation is None
    assert review.summary.startswith("Batch B-014: 100 of 100 items inspected, 10 failed (defect rate 10.0%).")
    assert "HOLD" in review.summary and "Seeded demo data" in review.summary
    assert all(f.detail.startswith(tr.RULE_PREFIX) for f in review.findings)


# ---- grounding and wording ------------------------------------------------------------------

def _all_text(review: BatchReview) -> str:
    return " ".join([review.summary] + [f.detail for f in review.findings])


@pytest.mark.parametrize("bid_items", ["b014", "ALL"])
def test_template_text_passes_the_number_guard(b014, bid_items):
    bid = b014 if bid_items == "b014" else _batch("B-TR-GUARD", plant_override() + plant_duplicates()
                                                   + plant_low_lighting() + plant_lot_cards()
                                                   + plant_second_opinion())
    outputs = tr.run_rule_tools(bid)
    review = tr.template_review(bid, outputs)
    assert invented_numbers(review, outputs) == []


def test_template_has_no_banned_words(b014):
    assert not BANNED.search(_all_text(tr.template_review(b014)))
    assert not BANNED.search(_all_text(tr.template_review(_batch("B-TR-WORDS", []))))


def test_clean_batch_template_says_no_findings():
    review = tr.template_review(_batch("B-TR-CLEAN2", []))
    assert review.findings == [] and "raised no findings" in review.summary
    assert "Seeded" not in review.summary


def test_rule_findings_are_deterministic(b014):
    outputs = tr.run_rule_tools(b014)
    assert tr.rule_findings(outputs) == tr.rule_findings(outputs)


def test_template_is_registered_for_the_review_agent(b014):
    assert _TEMPLATES["review"]({"batch_id": b014}) == tr.template_review(b014)
