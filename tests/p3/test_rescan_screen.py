"""frontend/src/buyer/Rescan.tsx (P3 Task 8): wording checks by regex (no browser, no node).

Every outcome reads as a small-sample check, never as proof; no banned words anywhere in the
file; the limits match the server; the screen talks only to the supplier's own API.
"""

from __future__ import annotations

import re
from pathlib import Path

from backend.app.services.rescan import outcome, service

ROOT = Path(__file__).resolve().parents[2]
TSX = (ROOT / "frontend" / "src" / "buyer" / "Rescan.tsx").read_text(encoding="utf-8")
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)


def test_no_banned_words_anywhere_in_the_screen():
    assert not BANNED.findall(TSX)


def test_every_outcome_title_says_small_sample_check():
    titles = re.findall(r'title: "([^"]+)"', TSX)
    assert len(titles) == 3 and all(t.startswith("Small-sample check: ") for t in titles)
    assert "consistent with the signed report" in titles[0]
    assert "not consistent with the signed report" in titles[1]
    assert "no conclusion" in titles[2]


def test_the_screen_says_it_is_not_proof():
    assert "this is not proof on its own" in TSX
    assert "cannot show that the whole lot is free of defects" in TSX
    assert "It is not an inspection of the lot." in TSX


def test_every_inconclusive_reason_has_plain_text():
    reasons = re.search(r"const why: Record<Reason, string> = \{(.*?)\};", TSX, re.S).group(1)
    assert set(re.findall(r"^\s*(\w+):", reasons, re.M)) =={"too_few_items", "model_mismatch", "conditions_differ"}


def test_the_limits_match_the_server():
    assert f"const MIN_ITEMS = {outcome.MIN_ITEMS};" in TSX
    assert f"const MAX_ITEMS = {service.MAX_ITEMS};" in TSX
    assert f"const MAX_FRAMES_PER_ITEM = {service.MAX_FRAMES_PER_ITEM};" in TSX


def test_damaged_items_can_be_marked_and_warnings_are_shown():
    assert "Mark damaged in transit" in TSX and "excluded: i.excluded" in TSX
    assert "r.condition_warnings.map" in TSX


def test_the_screen_calls_only_the_suppliers_api():
    urls = re.findall(r"fetch\(([^,]+),", TSX)
    assert urls == ["`${API_BASE}/batches/${encodeURIComponent(batchId)}/rescan`"]
    assert "http" not in TSX.replace("http://localhost", "")  # no external host anywhere
