"""api/history.py + services/history/view.py (P3 Task 9): the quality-history routes.

Owner reads a product's history and imports signed batches; the buyer of a batch reads its
product's history and nothing else; another unit or batch is 404, operators 403. Uses P2's
`world` (read-only) and, for the end-to-end part, scripts/seed_demo.py and scripts/seed_history.py.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

from backend.app.config import get_settings
from backend.app.db.models_buyer import BatchStatsRow
from backend.app.db.session import WriteSession
from backend.app.services.history.view import SEEDED_LABEL
from tests.p2.conftest import clock, world  # noqa: F401  (P2's fixtures, used read-only)

ROOT = Path(__file__).resolve().parents[2]
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
SIX = re.compile(r"^\d+\.\d{6}$")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
IMPORTS, PRODUCT, BATCH = "/history/imports", "/products/{}/history", "/batches/{}/history"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stats_row(unit: str, product: str, batch_id: str, month: int, fail: int, scanned: int = 100,
              seeded: bool = True, model: str = "pm-3", imported_at: str = "2026-12-01T00:00:00.000Z") -> BatchStatsRow:
    return BatchStatsRow(
        unit_id=unit, batch_id=batch_id, product_id=product, lot_id=f"LOT-{batch_id}", bundle_sha256=f"{month:064d}",
        root="a" * 64, key_fingerprint="F" * 16, signed_at=f"2026-{month:02d}-10T17:30:00.000Z", scanned=scanned,
        pass_count=scanned - fail, fail_count=fail, unsure_resolved=1, defect_rate=f"{fail / scanned:.6f}",
        defect_mix_json=json.dumps({"stain": fail}), model_version=model, rule_set_version="v3",
        rules_sha256="b" * 64, seeded=seeded, imported_at=imported_at)


@pytest.fixture
def rows(world):  # noqa: F811
    """Unit A, product P-A: 4 seeded + 1 real row. A stray row of unit B that names P-A."""
    with WriteSession.begin() as s:
        for m in range(1, 5):
            s.add(stats_row("U-A", "P-A", f"H-A-{m}", m, fail=2))
        s.add(stats_row("U-A", "P-A", "B-A", 6, fail=3, seeded=False))
        s.add(stats_row("U-B", "P-A", "B-LEAK", 5, fail=50))
        s.add(stats_row("U-B", "P-B", "B-B", 5, fail=1))
    return world


# ---- roles and scope -------------------------------------------------------------------------

def test_operators_get_403_everywhere(rows):
    w = rows
    for method, path, body in (("POST", IMPORTS, {"batch_id": "B-A"}), ("GET", PRODUCT.format("P-A"), None),
                               ("GET", BATCH.format("B-A"), None)):
        r = w.client.request(method, path, json=body, headers=w.auth("A_operator"))
        assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN", (path, r.text)


def test_a_buyer_cannot_import_or_read_by_product(rows):
    w = rows
    assert w.client.post(IMPORTS, json={"batch_id": "B-A"}, headers=w.auth("A_buyer")).status_code == 403
    assert w.client.get(PRODUCT.format("P-A"), headers=w.auth("A_buyer")).status_code == 403


def test_the_buyer_reads_their_own_batchs_product_history(rows):
    r = rows.client.get(BATCH.format("B-A"), headers=rows.auth("A_buyer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["product_id"] == "P-A"
    assert [x["batch_id"] for x in body["rows"]] == ["H-A-1", "H-A-2", "H-A-3", "H-A-4", "B-A"]
    assert "B-LEAK" not in r.text and "B-B" not in r.text


def test_the_buyer_of_one_batch_gets_404_for_another(rows):
    for bid in ("B-A2", "B-A-OPEN", "B-B", "B-NONE"):
        r = rows.client.get(BATCH.format(bid), headers=rows.auth("A_buyer"))
        assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND", bid


def test_another_unit_gets_404(rows):
    w = rows
    assert w.client.get(PRODUCT.format("P-A"), headers=w.auth("B_owner")).status_code == 404
    assert w.client.get(BATCH.format("B-A"), headers=w.auth("B_owner")).status_code == 404
    assert w.client.get(BATCH.format("B-A"), headers=w.auth("B_buyer")).status_code == 404
    assert w.client.get(PRODUCT.format("P-NONE"), headers=w.auth("A_owner")).status_code == 404


def test_a_same_named_product_in_another_unit_never_leaks(rows):
    for caller, path in (("A_owner", PRODUCT.format("P-A")), ("A_owner", BATCH.format("B-A"))):
        r = rows.client.get(path, headers=rows.auth(caller))
        assert r.status_code == 200 and "B-LEAK" not in r.text and len(r.json()["rows"]) == 5
    r = rows.client.get(PRODUCT.format("P-B"), headers=rows.auth("B_owner"))
    assert [x["batch_id"] for x in r.json()["rows"]] == ["B-B"]  # unit B's stray P-A row stays out too


# ---- the answer -------------------------------------------------------------------------------

def test_label_and_row_counts(rows):
    body = rows.client.get(PRODUCT.format("P-A"), headers=rows.auth("A_owner")).json()
    assert (body["label"], body["seeded_rows"], body["real_rows"]) == (SEEDED_LABEL, 4, 1)
    assert (body["baseline_n"], body["sigmas"]) == (20, 3)
    assert body["segments"][0]["provisional"] is True and body["segments"][0]["centre"] == "0.022000"


def test_defect_mix_total_sums_the_rows_shown(rows):
    body = rows.client.get(PRODUCT.format("P-A"), headers=rows.auth("A_owner")).json()
    assert body["defect_mix_total"] == {"stain": 4 * 2 + 3}
    body = rows.client.get(PRODUCT.format("P-A") + "?from=2026-06-01", headers=rows.auth("A_owner")).json()
    assert body["defect_mix_total"] == {"stain": 3}


def test_csv_export_has_one_row_per_batch_and_the_seeded_label(rows):
    import csv
    import io

    r = rows.client.get(PRODUCT.format("P-A") + ".csv", headers=rows.auth("A_owner"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == 'attachment; filename="history-P-A.csv"'
    lines = r.text.splitlines()
    assert lines[0].startswith("# SEEDED data present")
    table = list(csv.DictReader(io.StringIO("\n".join(lines[1:]))))
    assert [t["batch_id"] for t in table] == ["H-A-1", "H-A-2", "H-A-3", "H-A-4", "B-A"]
    assert table[-1]["seeded"] == "false" and table[0]["seeded"] == "true" and table[-1]["fail_stain"] == "3"
    assert table[0]["p"] == "0.020000" and table[0]["signal"] in ("true", "false")
    assert "B-LEAK" not in r.text


def test_csv_follows_the_same_access_rules(rows):
    w = rows
    assert w.client.get(BATCH.format("B-A") + ".csv", headers=w.auth("A_buyer")).status_code == 200
    assert w.client.get(PRODUCT.format("P-A") + ".csv", headers=w.auth("A_buyer")).status_code == 403
    assert w.client.get(PRODUCT.format("P-A") + ".csv", headers=w.auth("A_operator")).status_code == 403
    assert w.client.get(BATCH.format("B-B") + ".csv", headers=w.auth("A_buyer")).status_code == 404
    assert w.client.get(PRODUCT.format("P-A") + ".csv", headers=w.auth("B_owner")).status_code == 404


def test_csv_cells_cannot_start_a_spreadsheet_formula():
    from backend.app.services.history.view import _cell

    assert _cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _cell("-1") == "'-1" and _cell("stain") == "stain"
    assert _cell(True) == "true" and _cell(None) == "" and _cell(3) == "3"


def test_no_label_when_nothing_seeded_is_shown(rows):
    body = rows.client.get(PRODUCT.format("P-A") + "?from=2026-06-01", headers=rows.auth("A_owner")).json()
    assert (body["label"], body["seeded_rows"], body["real_rows"]) == (None, 0, 1)


def test_six_decimal_strings_iso_dates_no_floats(rows):
    r = rows.client.get(PRODUCT.format("P-A"), headers=rows.auth("A_owner"))
    body = r.json()

    def walk(v):
        assert not isinstance(v, float), v
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        if isinstance(v, list):
            for x in v:
                walk(x)

    walk(body)
    for p in body["points"]:
        assert all(SIX.match(p[k]) for k in ("p", "ucl", "lcl")) and ISO.match(p["signed_at"])
    for row in body["rows"]:
        assert SIX.match(row["defect_rate"]) and ISO.match(row["signed_at"]) and "pass" in row and "pass_" not in row
    assert "root" not in body["rows"][0] and "lot_id" not in body["rows"][0]  # only what the chart needs


def test_no_store_and_no_banned_words(rows):
    for caller, path in (("A_owner", PRODUCT.format("P-A")), ("A_buyer", BATCH.format("B-A")),
                         ("A_owner", PRODUCT.format("P-NONE"))):
        r = rows.client.get(path, headers=rows.auth(caller))
        assert r.headers["cache-control"] == "no-store" and not BANNED.search(r.text), path


def test_the_window_picks_points_but_never_moves_the_baseline(rows):
    w = rows
    whole = w.client.get(PRODUCT.format("P-A"), headers=w.auth("A_owner")).json()
    part = w.client.get(PRODUCT.format("P-A") + "?from=2026-02-01&to=2026-03-31", headers=w.auth("A_owner")).json()
    assert [p["batch_id"] for p in part["points"]] == ["H-A-2", "H-A-3"]
    assert part["segments"] == whole["segments"]
    assert (part["date_from"], part["date_to"]) == ("2026-02-01T00:00:00.000Z", "2026-03-31T23:59:59.999Z")
    stamp = w.client.get(PRODUCT.format("P-A") + "?to=2026-02-10T17:30:00Z", headers=w.auth("A_owner")).json()
    assert [p["batch_id"] for p in stamp["points"]] == ["H-A-1", "H-A-2"]  # the bound is inclusive


@pytest.mark.parametrize("query", ["?from=yesterday", "?to=2026-13-01", "?from=2026-05-01&to=2026-04-01",
                                   "?from=2026-01-01T10:00:00", "?from=" + "9" * 41])
def test_bad_windows_are_refused(rows, query):
    r = rows.client.get(PRODUCT.format("P-A") + query, headers=rows.auth("A_owner"))
    assert r.status_code == 422 and not BANNED.search(r.text), (query, r.text)


def test_the_latest_import_of_a_batch_is_shown_once(rows):
    with WriteSession.begin() as s:
        s.add(stats_row("U-A", "P-A", "H-A-2", 99, fail=7, imported_at="2026-12-05T00:00:00.000Z"))
    body = rows.client.get(PRODUCT.format("P-A"), headers=rows.auth("A_owner")).json()
    h2 = [x for x in body["rows"] if x["batch_id"] == "H-A-2"]
    assert len(h2) == 1 and h2[0]["fail"] == 7 and len(body["points"]) == 5


# ---- POST /history/imports ----------------------------------------------------------------------

def test_an_unsigned_batch_is_409(rows):
    r = rows.client.post(IMPORTS, json={"batch_id": "B-A-OPEN"}, headers=rows.auth("A_owner"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "BAD_TRANSITION"


def test_another_units_batch_is_404(rows):
    for bid in ("B-B", "B-NONE"):
        r = rows.client.post(IMPORTS, json={"batch_id": bid}, headers=rows.auth("A_owner"))
        assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND", bid


def test_a_signed_batch_without_a_stored_signature_is_refused(rows):
    r = rows.client.post(IMPORTS, json={"batch_id": "B-A"}, headers=rows.auth("A_owner"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "VERIFY_FAILED"


def test_the_body_is_strict(rows):
    for body in ({}, {"batch_id": ""}, {"batch_id": "B-A", "root": "x"}):
        assert rows.client.post(IMPORTS, json=body, headers=rows.auth("A_owner")).status_code == 422, body


@pytest.fixture(scope="module")
def seeded_bundles(tmp_path_factory):
    script = _load("seed_history_script_api", ROOT / "scripts" / "seed_history.py")
    return script, script.build_bundles(tmp_path_factory.mktemp("history_seed_api"))


@pytest.fixture
def demo_unit(world, tmp_path, monkeypatch):  # noqa: F811
    """seed_demo's unit U-01 with B-014 signed in the database, and its owner logged in."""
    monkeypatch.setattr(get_settings(), "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(get_settings(), "USE_STUBS_TRUST", False)
    demo = _load("seed_demo_api", ROOT / "scripts" / "seed_demo.py")
    demo.main(out_dir=tmp_path / "seed", load_db=True)
    r = world.client.post("/auth/login", json={"unit_id": "U-01", "name": demo.DEMO_OWNER_NAME,
                                               "secret": demo.DEMO_OWNER_PASSWORD})
    assert r.status_code == 200, r.text
    world.tokens["U01_owner"] = r.json()["access_token"]
    return world


def test_the_owner_imports_a_signed_batch_then_it_is_unchanged(demo_unit):
    w = demo_unit
    first = w.client.post(IMPORTS, json={"batch_id": "B-014"}, headers=w.auth("U01_owner"))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["status"] == "imported" and body["stats"]["batch_id"] == "B-014"
    assert (body["stats"]["fail"], body["stats"]["defect_rate"], body["stats"]["pass"]) == (10, "0.100000", 90)
    again = w.client.post(IMPORTS, json={"batch_id": "B-014"}, headers=w.auth("U01_owner"))
    assert again.json() == {"status": "unchanged", "stats": body["stats"]}
    assert w.client.post(IMPORTS, json={"batch_id": "B-014"}, headers=w.auth("A_owner")).status_code == 404


def test_the_seeded_history_end_to_end(demo_unit, seeded_bundles):
    w = demo_unit
    script, bundles = seeded_bundles
    script.seed_history(bundles=bundles)
    body = w.client.get(PRODUCT.format("P01"), headers=w.auth("U01_owner")).json()
    assert (body["label"], body["seeded_rows"], body["real_rows"], len(body["rows"])) == (SEEDED_LABEL, 45, 0, 45)
    assert [(p["batch_id"], p["p"], p["ucl"]) for p in body["points"] if p["signal"]] == \
        [("H-202610-2", "0.090909", "0.066056"), ("B-014", "0.100000", "0.065834")]
    assert [(s["model_version"], s["centre"]) for s in body["segments"]] == [("pm-2", "0.030144"), ("pm-3", "0.021914")]
    assert [(a["kind"], a["at_batch_id"]) for a in body["annotations"]] == [("rules", "H-202603-1"),
                                                                             ("model", "H-202605-1")]
    link = w.client.post("/auth/buyer-links", json={"batch_id": "B-014", "buyer_label": "QA"},
                         headers=w.auth("U01_owner"))
    assert link.status_code == 201, link.text
    w.tokens["U01_buyer"] = link.json()["token"]
    as_buyer = w.client.get(BATCH.format("B-014"), headers=w.auth("U01_buyer"))
    assert as_buyer.status_code == 200 and as_buyer.json()["rows"] == body["rows"]
    assert w.client.get(PRODUCT.format("P01"), headers=w.auth("A_owner")).status_code == 404
