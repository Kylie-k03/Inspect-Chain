"""Report Tasks 2 and 3: defect cards, overlays, charts, clean-batch evidence, gallery, alerts,
PDF output. Uses real images made with Pillow; P1's stored scan data is supplied per test."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select

from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.db.models_buyer import ReportRow
from backend.app.db.models_core import Batch
from backend.app.db.session import SessionLocal
from backend.app.schemas.detection import DetectionResult, GateResult, Region
from backend.app.schemas.rule_set import Rule, RuleSet
from backend.app.services.report import builder, cards, charts, evidence, overlays, pdf
from backend.app.services.report.manifest_builder import build_manifest
from tests.fixtures import draft

ROOT = Path(__file__).resolve().parents[2]
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
UNIT, BID = "U-RS", "B-RS"
ROI = {"x": 200, "y": 100, "w": 400, "h": 300, "ref_width": 800, "ref_height": 600}
RULES = RuleSet(version="v1", provenance="buyer", source_sha256="0" * 64, rules=[
    Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None, source="buyer")])
H64, FP = "ab" * 32, "B4789E9C48E73079"


# ---- helpers ------------------------------------------------------------------------------

def _png(size, colour) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format="PNG")
    return out.getvalue()


def _photo(seed: int) -> bytes:
    """A 1600 x 1200 photo (twice the reference size) with a dark spot inside the ROI."""
    img = Image.new("RGB", (1600, 1200), (200, 200, 190 + seed % 10))
    ImageDraw.Draw(img).ellipse([700, 400, 760, 460], fill=(60, 40, 30))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _store_photo(data: bytes) -> str:
    sha = hashlib.sha256(data).hexdigest()
    folder = get_settings().DATA_DIR / "fullres" / UNIT
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sha}.png").write_bytes(data)
    return sha


def _heatmap(name: str) -> str:
    rel = f"heatmaps/test/{name}.png"
    path = get_settings().DATA_DIR / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png((224, 224), (0, 0, 255)))
    return rel


def _det(heat: str | None, boxes=((56, 56, 112, 112),), aligned=None) -> DetectionResult:
    gate = GateResult(ok=True, messages=[], checks={"brightness": "pass"}, lighting_score="0.820000",
                      sharpness="0.500000", aligned=aligned)
    return DetectionResult(ok=True, reason=None, score="0.700000", anomaly_map_path=heat, glare_masked_pct="0.000000",
                           regions=[Region(box=b, area_pct_of_roi="2.500000") for b in boxes],
                           model_version="pm-3", threshold_pass="0.410000", threshold_unsure="0.550000", gate=gate)


def _batch(**over) -> Batch:
    b = Batch(batch_id=BID, unit_id=UNIT, product_id="P-RS", lot_id="LOT-RS", size=10, status="signed",
              roi_json=json.dumps(ROI), model_version="pm-3", threshold_pass="0.410000",
              threshold_unsure="0.550000", threshold_status="provisional", rule_set_version="v1",
              rules_sha256="0" * 64, seeded=False,
              buyer_limits_json=json.dumps({"max_defect_rate": "0.050000", "min_coverage": "1.000000"}))
    for k, v in over.items():
        setattr(b, k, v)
    return b


def _rec(i: int, final="pass", ai=None, score="0.300000", **over) -> dict:
    ai = ai or final
    fail = final == "fail"
    fields = dict(serial_id=f"{BID}-{i:04d}", batch_id=BID, operator_id="op1", ai_verdict=ai, final_verdict=final,
                  detector_score=score, defect_type="stain" if fail else None,
                  severity_pct="2.500000" if fail else "0.000000", rule_id="R-stain-v1" if fail else None,
                  rule_result="reject" if fail else None, image_sha256_full=hashlib.sha256(f"x{i}".encode()).hexdigest(),
                  timestamp=f"2026-12-01T{8 + i // 4:02d}:{i % 60:02d}:00.000Z")
    return draft(**{**fields, **over})


def _html(batch: Batch, records: list[dict], seed: int = 7) -> str:
    m = build_manifest(batch, records)
    return builder.render_page(m, RULES, H64, FP, "2026-12-01T12:00:00.000Z",
                               builder.report_sections(batch, m, records, seed))


@pytest.fixture
def scan_data(monkeypatch):
    """serial -> DetectionResult, as P1's scored_scans would give it."""
    data: dict[str, DetectionResult] = {}
    monkeypatch.setattr(cards, "_detections", lambda batch_id: data)
    return data


# ---- coordinates --------------------------------------------------------------------------

def test_roi_scales_from_the_reference_photo_like_p1():
    from backend.app.services.vision.preprocess import _scale_box
    import numpy as np

    img = np.zeros((1200, 1600, 3), dtype=np.uint8)
    p1 = _scale_box((ROI["x"], ROI["y"], ROI["w"], ROI["h"]), (ROI["ref_width"], ROI["ref_height"]), img)
    assert overlays.roi_box_in_image(ROI, (1600, 1200)).as_tuple() == p1 == (400, 200, 800, 600)


def test_region_box_goes_back_onto_the_photo_with_the_inverse_transform():
    roi = overlays.roi_box_in_image(ROI, (1600, 1200))
    # heatmap 224 px square; ROI 800 x 600 photo px: x scales by 800/224, y by 600/224
    assert overlays.region_to_image((56, 56, 112, 112), (224, 224), roi).as_tuple() == (600, 350, 400, 300)
    assert overlays.region_to_image((0, 0, 224, 224), (224, 224), roi).as_tuple() == roi.as_tuple()


def test_the_box_is_drawn_where_the_transform_says():
    photo = _png((1600, 1200), (255, 255, 255))
    jpeg = overlays.photo_with_boxes(photo, ROI, [(56, 56, 112, 112)], (224, 224))
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    assert img.size == (900, 675)  # downscaled to MAX_SIDE
    f = 900 / 1600
    x, y = round(600 * f), round(350 * f)  # top-left corner of the region on the small image
    r, g, b = img.getpixel((x + 1, y + 30))
    assert r > 180 and g < 90 and b > 110  # magenta edge
    r, g, b = img.getpixel((x + 60, y + 60))
    assert min(r, g, b) > 230  # inside the box stays white


def test_huge_photos_are_downscaled_and_carry_no_exif():
    jpeg = overlays.photo_with_boxes(_png((4000, 3000), (10, 20, 30)), None, [], None)
    img = Image.open(io.BytesIO(jpeg))
    assert max(img.size) == overlays.MAX_SIDE and not img.getexif()


# ---- defect cards -------------------------------------------------------------------------

def test_cards_show_photo_and_heatmap_when_the_hash_matches(scan_data):
    photo = _photo(1)
    rec = _rec(1, "fail", score="0.700000", image_sha256_full=_store_photo(photo))
    scan_data[rec["serial_id"]] = _det(_heatmap("a"))
    [card], total = cards.defect_cards(_batch(), [rec, _rec(2)])
    assert total == 1 and card.photo.startswith("data:image/jpeg;base64,") and card.closeup
    assert card.flags == [] and card.margin_text == "0.290000 above the threshold"
    assert (card.defect_type, card.severity_pct, card.operator_id) == ("stain", "2.500000", "op1")


def test_a_missing_photo_is_a_placeholder_and_a_flag_never_a_crash(scan_data):
    rec = _rec(1, "fail")
    scan_data[rec["serial_id"]] = _det(None)
    [card], _ = cards.defect_cards(_batch(), [rec])
    assert card.photo is None and card.closeup is None
    assert set(card.flags) == {"IMAGE_MISSING", "HEATMAP_MISSING"}


def test_a_photo_that_does_not_match_the_signed_hash_is_not_shown(scan_data):
    rec = _rec(1, "fail")
    folder = get_settings().DATA_DIR / "fullres" / UNIT
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{rec['image_sha256_full']}.png").write_bytes(_photo(2))  # different bytes, same name
    scan_data[rec["serial_id"]] = _det(_heatmap("b"))
    [card], _ = cards.defect_cards(_batch(), [rec])
    assert card.photo is None and "IMAGE_HASH_MISMATCH" in card.flags


def test_seeded_items_without_scan_data_get_a_flag(scan_data):
    [card], _ = cards.defect_cards(_batch(), [_rec(1, "fail")])
    assert card.flags == ["NO_SCAN_DATA"] and card.photo is None


def test_a_broken_image_file_gives_a_placeholder(scan_data):
    data = b"\x89PNG not really"
    rec = _rec(1, "fail", image_sha256_full=_store_photo(data))
    scan_data[rec["serial_id"]] = _det(_heatmap("c"))
    [card], _ = cards.defect_cards(_batch(), [rec])
    assert card.photo is None and "IMAGE_UNREADABLE" in card.flags


def test_aligned_items_say_the_box_position_is_approximate(scan_data):
    rec = _rec(1, "fail", image_sha256_full=_store_photo(_photo(3)))
    scan_data[rec["serial_id"]] = _det(_heatmap("d"), aligned=True)
    [card], _ = cards.defect_cards(_batch(), [rec])
    assert "ALIGNED" in card.flags and card.photo


def test_cards_are_in_serial_order_and_capped(scan_data, monkeypatch):
    monkeypatch.setattr(cards, "MAX_CARDS", 3)
    recs = [_rec(i, "fail") for i in (5, 1, 4, 2, 3)]
    got, total = cards.defect_cards(_batch(), recs)
    assert [c.serial_id for c in got] == [f"{BID}-0001", f"{BID}-0002", f"{BID}-0003"] and total == 5


def test_override_and_unsure_decisions_are_described(scan_data):
    over = _rec(1, "fail", ai="pass", human_override={"operator_id": "op3", "decision": "fail", "reason": "visible tear"})
    unsure = _rec(2, "fail", ai="unsure", human_override={"operator_id": "op2", "decision": "fail", "reason": "stain"})
    a, b = cards.defect_cards(_batch(), [over, unsure])[0]
    assert a.override == "op3 changed the AI call PASS to FAIL: visible tear"
    assert b.override == "op2 decided this UNSURE item as FAIL: stain"


# ---- charts -------------------------------------------------------------------------------

def test_charts_with_no_data_draw_nothing():
    assert charts.defect_mix_svg({}) is None and charts.defect_mix_svg({"stain": 0}) is None
    assert charts.hourly_svg([]) is None


def test_defect_mix_bars_are_ordered_and_labelled_with_counts():
    svg = charts.defect_mix_svg({"tear": 2, "stain": 5, "crease": 2})
    assert svg.index(">stain<") < svg.index(">crease<") < svg.index(">tear<")
    assert ">5<" in svg and ">2<" in svg


@pytest.mark.parametrize("top, ticks", [(1, [0, 1]), (2, [0, 1, 2]), (5, [0, 1, 2, 3, 4, 5]),
                                        (10, [0, 2, 4, 6, 8, 10]), (20, [0, 5, 10, 15, 20]),
                                        (50, [0, 10, 20, 30, 40, 50])])
def test_axis_ticks_are_whole_counts(top, ticks):
    assert charts._ticks(top) == ticks


def test_hourly_chart_counts_scans_and_fails_per_hour():
    recs = [_rec(i, "fail" if i in (1, 5) else "pass") for i in range(1, 9)]
    svg = charts.hourly_svg(recs)
    assert "08:00 UTC: 3 scans, 1 FAIL" in svg and "09:00 UTC: 4 scans, 1 FAIL" in svg


# ---- evidence and gallery -----------------------------------------------------------------

def test_photo_uploads_list_only_records_with_the_signed_file_marker(scan_data):
    live = _rec(1, camera_id="rear 960x1280")
    upload = _rec(2, camera_id="source=file upload 960x1280")
    report = _html(_batch(), [live, upload])
    assert f'Photo uploads (source=file)</strong><br>{upload["serial_id"]}</p>' in report
    assert "Photo uploads (source=file)" not in _html(_batch(), [live])


def test_clean_batch_still_shows_its_evidence(scan_data):
    recs = [_rec(i, score=f"0.{300 + i:03d}000") for i in range(1, 11)]
    html = _html(_batch(), recs)
    assert "No defects detected within scope." in html and "10 of 10 items inspected" in html
    assert "The highest score among them was <strong>0.310000</strong>" in html
    assert "0.100000 below the PASS threshold 0.410000" in html
    assert "Calibration (held-out" not in html and "calibration figures for model pm-3 are not stored" in html
    assert "Capture checks" in html and "No alert rule fired during this batch." in html
    assert "No AQL sampling plan is configured" in html and not BANNED.search(html)


def test_defective_batch_shows_cards_charts_and_person_decisions(scan_data):
    recs = [_rec(i) for i in range(1, 9)] + [_rec(9, "fail", score="0.700000"),
                                              _rec(10, "pass", ai="fail", score="0.650000",
                                                   human_override={"operator_id": "op3", "decision": "pass",
                                                                   "reason": "dust, wiped"})]
    html = _html(_batch(), recs)
    assert f"{BID}-0009: stain" in html and "FAIL items by defect type" in html
    assert "Items passed by a person" in html and "dust, wiped" in html
    assert "Scans and FAIL items by hour" in html and not BANNED.search(html)


def test_unsure_items_are_listed_with_their_decision():
    recs = [_rec(1), _rec(2, "pass", ai="unsure", score="0.480000",
                           human_override={"operator_id": "op2", "decision": "pass", "reason": "glare"})]
    ev = evidence.evidence(_batch(size=2), build_manifest(_batch(size=2), recs), recs)
    assert ev.unsure == [{"serial_id": f"{BID}-0002", "score": "0.480000", "final": "PASS",
                          "operator_id": "op2", "reason": "glare"}]


def test_gallery_closest_calls_then_a_seeded_sample_that_repeats():
    recs = [_rec(i, score=f"0.{200 + i:03d}000") for i in range(1, 21)]
    g1, g2 = evidence.gallery(_batch(), recs, seed=11), evidence.gallery(_batch(), recs, seed=11)
    assert [i.serial_id for i in g1.closest] == [f"{BID}-{n:04d}" for n in (20, 19, 18, 17, 16)]
    assert [i.serial_id for i in g1.sample] == [i.serial_id for i in g2.sample]
    assert len(g1.sample) == evidence.RANDOM_N and g1.population == 15
    assert not {i.serial_id for i in g1.sample} & {i.serial_id for i in g1.closest}
    other = evidence.gallery(_batch(), recs, seed=12)
    assert [i.serial_id for i in other.sample] != [i.serial_id for i in g1.sample]


def test_gallery_seed_comes_from_the_signed_manifest_hash():
    assert evidence.gallery_seed("0000002a" + "f" * 56) == 42


def test_alerts_section_replays_the_alert_rules():
    recs = [_rec(i) for i in range(1, 31)] + [_rec(i, "fail") for i in range(31, 41)]
    alerts = evidence.mid_shift_alerts(_batch(size=40), recs)
    assert alerts and alerts[0].startswith("Final FAIL rate was")


# ---- the full build on the seeded batch ---------------------------------------------------

@pytest.fixture(scope="module")
def b014(tmp_path_factory) -> str:
    spec = importlib.util.spec_from_file_location("seed_demo_rs", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(out_dir=tmp_path_factory.mktemp("seed"), load_db=True)
    return "B-014"


def _report_row(batch_id: str) -> ReportRow:
    with SessionLocal() as s:
        return s.scalars(select(ReportRow).where(ReportRow.batch_id == batch_id)).all()


def test_b014_report_has_every_section_and_both_alerts(b014):
    html = builder.build(b014).read_text(encoding="utf-8")
    assert "Defects found" in html and "What was inspected" in html and "Passed items" in html
    assert html.count('class="card"') == 10  # B-014 has 10 final FAIL items
    assert "No stored scan data on this server" in html  # seeded: no photos, placeholders
    alerts = re.findall(r"<li>((?:Final FAIL rate|op3 changed)[^<]*)</li>", html)
    assert len(alerts) == 2  # the handover's two: defect rate at seq 29, op3 override rate at seq 38
    assert alerts[0].startswith("Final FAIL rate was 6.7% over scans")
    assert alerts[1].startswith("op3 changed 66.7% of their AI FAIL calls to PASS over scans")
    assert "SEEDED DEMO DATA" in html and not BANNED.search(html)


def test_rebuilds_are_identical_and_keep_one_reports_row_with_the_seed(b014):
    a = builder.build(b014).read_bytes()
    b = builder.build(b014).read_bytes()
    assert a == b
    [row] = _report_row(b014)
    assert row.renderer == "html" and row.path == f"reports/U-01/{b014}.html"
    assert row.gallery_seed == evidence.gallery_seed(row.manifest_sha256)


def test_a_stored_seed_is_reused(b014):
    builder.build(b014)
    from backend.app.db.session import WriteSession
    with WriteSession.begin() as s:
        s.scalars(select(ReportRow).where(ReportRow.batch_id == b014)).one().gallery_seed = 99
    html = builder.build(b014).read_text(encoding="utf-8")
    assert "with seed 99" in html


def test_records_that_no_longer_match_the_signed_root_stop_the_build(b014, monkeypatch):
    from backend.app.services.trust.append import records_for_batch

    real = records_for_batch(b014)
    edited = [dict(r) for r in real]
    edited[-1]["operator_id"] = edited[-1]["operator_id"] + "x"  # the last record: only the root can show it
    monkeypatch.setattr(builder, "records_for_batch", lambda bid, s=None: edited)
    with pytest.raises(DomainError) as e:
        builder.build(b014)
    assert e.value.code.value == "VERIFY_FAILED"


def test_without_a_browser_the_html_is_kept_and_recorded(b014, monkeypatch):
    monkeypatch.setattr(get_settings(), "REPORT_PDF", True)
    monkeypatch.setattr(pdf, "find_browser", lambda: None)
    path = builder.build(b014)
    assert path.suffix == ".html" and not path.with_suffix(".pdf").exists()
    assert _report_row(b014)[0].renderer == "html"


@pytest.mark.skipif(pdf.find_browser() is None, reason="no Edge or Chrome on this machine")
def test_pdf_is_printed_by_the_local_browser_and_served(b014, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.main import app

    monkeypatch.setattr(get_settings(), "REPORT_PDF", True)
    path = builder.build(b014)
    assert path.suffix == ".pdf" and path.read_bytes()[:5] == b"%PDF-"
    assert path.stat().st_size < 5 * 1024 * 1024  # "a few megabytes" at most
    assert _report_row(b014)[0].renderer.endswith("-headless")

    c = TestClient(app)
    tok = c.post("/auth/login", json={"unit_id": "U-01", "name": "owner", "secret": "demo-owner-pass"}).json()
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    r = c.get(f"/batches/{b014}/report", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-"
    assert r.headers["content-disposition"] == f'inline; filename="report-{b014}.pdf"'
    r = c.get(f"/batches/{b014}/report?format=html", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    path.unlink()  # later tests in the session expect the HTML report
