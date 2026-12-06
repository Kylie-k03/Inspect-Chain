"""frontend/src/buyer/History.tsx (P3 Task 9): checks by regex (no browser, no node).

SEEDED and "Provisional limits" are shown, the annotation labels read "Model a to b" and
"Rules a to b", no banned words, no external host, and the screen's types match the API's
HistoryOut, Point, Segment and Annotation fields (so the limits drawn are the server's).
"""

from __future__ import annotations

import re
from pathlib import Path

from backend.app.services.history.spc import Annotation, Point, Segment
from backend.app.services.history.view import SEEDED_LABEL, HistoryOut, HistoryRow

ROOT = Path(__file__).resolve().parents[2]
TSX = (ROOT / "frontend" / "src" / "buyer" / "History.tsx").read_text(encoding="utf-8")
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)


def ts_fields(name: str) -> set[str]:
    body = re.search(r"export interface " + name + r" \{(.*?)\n\}", TSX, re.S).group(1)
    return set(re.findall(r"^\s*(\w+)\??:", body, re.M))


def api_fields(model) -> set[str]:
    return {f.alias or n for n, f in model.model_fields.items()}


def test_no_banned_words_anywhere_in_the_screen():
    assert not BANNED.findall(TSX)


def test_no_external_host():
    assert not re.search(r"https?://", TSX)
    assert not re.search(r"<(script|link|img)\b[^>]*\bsrc=", TSX)
    assert "${API_BASE}" in TSX and 'from "../lib/api"' in TSX


def test_seeded_is_visible_on_the_chart_and_the_table():
    assert TSX.count("<SeededBadge label={data.label} />") == 3  # chart card, defect-mix card and table card
    assert '<span className="seeded">SEEDED</span>' in TSX  # each seeded table row
    assert "{data.seeded_rows} seeded row(s), {data.real_rows} real row(s)." in TSX
    assert SEEDED_LABEL == "SEEDED data present"


def test_provisional_limits_are_labelled():
    assert TSX.count("Provisional limits") >= 2 and "s.provisional" in TSX


def test_annotations_read_model_and_rules_changes():
    assert '`${a.kind === "model" ? "Model" : "Rules"} ${a.from_version ?? "none"} to ${a.to_version ?? "none"}`' in TSX
    assert 'strokeDasharray="4 3"' in TSX


def test_the_types_match_the_api():
    assert ts_fields("HistoryOut") == api_fields(HistoryOut)
    assert ts_fields("Point") == api_fields(Point)
    assert ts_fields("Segment") == api_fields(Segment)
    assert ts_fields("Annotation") == api_fields(Annotation)
    assert ts_fields("HistoryRow") == api_fields(HistoryRow)


def test_limits_and_signals_come_from_the_server():
    assert "y(p.ucl)" in TSX and "y(p.lcl)" in TSX and "y(s.centre)" in TSX  # the server's limits, drawn
    assert "p.signal ?" in TSX  # the server's decision, never recomputed here
    assert not re.search(r"Number\([^)]*\)\s*[<>]=?\s*Number\(", TSX)  # no float comparisons of rates
    assert "Math.sqrt" not in TSX


def test_points_red_hollow_or_filled():
    assert 'p.signal ? "var(--bad, #b3261e)"' in TSX
    assert 'fill={p.seeded ? "var(--card, #fff)" : colour}' in TSX


def test_routes_and_tokens():
    assert "/batches/${encodeURIComponent(props.batchId)}/history" in TSX
    assert "/products/${encodeURIComponent(props.productId)}/history" in TSX
    assert 'import { buyerToken } from "./Rescan"' in TSX and "request<HistoryOut>(path)" in TSX
    assert 'q.set("from", from)' in TSX and 'q.set("to", to)' in TSX


def test_empty_error_and_loading_states():
    assert "No signed batches in this history" in TSX
    assert "The quality history could not be loaded." in TSX
    assert "Loading the quality history" in TSX
    assert "Choose a product or a batch" in TSX
