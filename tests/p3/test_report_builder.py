"""services/report/builder.py (P3 Task 1): page 1 of the report, from the SIGNED manifest."""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest
from markupsafe import escape
from sqlalchemy import update

from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.db.models_core import Batch, SignatureRow
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.schemas.rule_set import Rule, RuleSet
from backend.app.services.report import builder
from backend.app.services.report import manifest_builder
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from tests.fixtures import draft

ROOT = Path(__file__).resolve().parents[2]
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
B014 = "B-014"
H64 = "ab" * 32
FP = "B4789E9C48E73079"


@pytest.fixture(scope="module")
def b014(tmp_path_factory) -> str:
    spec = importlib.util.spec_from_file_location("seed_demo_rb", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(out_dir=tmp_path_factory.mktemp("seed"), load_db=True)
    return B014


@pytest.fixture
def signed(b014) -> dict:
    with SessionLocal() as s:
        sig = s.get(SignatureRow, b014)
        return {"manifest": json.loads(sig.manifest_json), "covers": json.loads(sig.covers_json),
                "fingerprint": sig.fingerprint, "signed_at": sig.signed_at}


@pytest.fixture
def page(b014) -> str:
    return builder.build(b014).read_text(encoding="utf-8")


RULES = RuleSet(version="v1", provenance="buyer", source_sha256="0" * 64, rules=[
    Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None, source="buyer")])


def _render(manifest: dict, **over) -> str:
    args = {"rules": RULES, "root": H64, "fingerprint": FP, "signed_at": "2026-11-26T17:30:00.000Z"}
    args.update(over)
    return builder.render_page(manifest, **args)


def _clean(signed_manifest: dict, **over) -> dict:
    m = copy.deepcopy(signed_manifest)
    m.update({"fail": 0, "pass": m["scanned"], "defect_rate": "0.000000", "defect_mix": {}, "flags": [],
              "dispatch": {"decision": "ready", "reasons": []}, "seeded": False})
    m.update(over)
    return m


# ---- the seeded batch ---------------------------------------------------------------------

def test_build_writes_a_non_empty_html_file_per_unit(b014):
    path = builder.build(b014)
    assert path == get_settings().DATA_DIR / "reports" / "U-01" / f"{b014}.html"
    assert path.stat().st_size > 0 and path.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_page_shows_the_manifest_summary(page, signed):
    m = signed["manifest"]
    assert f"{m['scanned']} of {m['batch_size']} items inspected" in page
    assert ">90<" in page and ">10<" in page and "10.0%" in page  # pass, fail, defect rate
    assert f">{m['unsure_resolved']}<" in page and f">{m['overrides']}<" in page


def test_page_shows_the_dispatch_decision_and_every_reason(page, signed):
    assert "HOLD" in page
    for reason in signed["manifest"]["dispatch"]["reasons"]:
        assert str(escape(reason)) in page


def test_page_shows_every_rule_with_its_fail_count(page, signed):
    m = signed["manifest"]
    assert m["rule_set_version"] in page and m["rules_sha256"] in page
    for defect_type, n in m["defect_mix"].items():
        assert re.search(rf"<td>{defect_type}</td>.*?<td class=\"num\">{n}</td></tr>", page)


def test_page_shows_the_audit_flags(page, signed):
    for f in signed["manifest"]["flags"]:
        assert builder.FLAG_LABELS[f["code"]] in page


def test_seeded_batch_has_the_seeded_banner(page):
    assert "SEEDED DEMO DATA" in page


def test_qr_link_follows_c044_with_the_signed_root_and_fingerprint(page, signed):
    root, fp = signed["covers"]["root"], signed["fingerprint"]
    base = get_settings().PUBLIC_BASE_URL.rstrip("/")
    link = f"{base}/verifier/index.html#root={root}&amp;fp={fp}"  # & is escaped inside HTML
    assert f'href="{link}"' in page
    assert re.search(r"index\.html#root=[0-9a-f]{64}&amp;fp=[0-9A-F]{16}", page)
    assert "<svg" in page  # the QR code itself


def test_two_builds_give_identical_bytes(b014):
    first = builder.build(b014).read_bytes()
    assert builder.build(b014).read_bytes() == first


def test_no_banned_wording_on_the_page_or_in_the_template(page, signed):
    template = (Path(builder.__file__).parent / "templates" / "report.html").read_text(encoding="utf-8")
    clean = _render(_clean(signed["manifest"]))
    for text in (page, template, clean):
        assert not BANNED.search(text), BANNED.search(text)


# ---- rendered from the signed manifest ----------------------------------------------------

def test_page_uses_the_signed_manifest_not_a_recount(b014, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("build() must not recompute the manifest")

    monkeypatch.setattr(manifest_builder, "manifest", boom)
    monkeypatch.setattr(manifest_builder, "build_manifest", boom)
    assert builder.build(b014).exists()


def test_a_stored_manifest_that_does_not_match_the_signature_is_refused(b014):
    with SessionLocal() as s:
        original = s.get(SignatureRow, b014).manifest_json
    tampered = original.replace('"fail":10', '"fail":9')
    assert tampered != original
    with WriteSession.begin() as s:
        s.execute(update(SignatureRow).where(SignatureRow.batch_id == b014).values(manifest_json=tampered))
    try:
        with pytest.raises(DomainError) as e:
            builder.build(b014)
        assert e.value.code.value == "VERIFY_FAILED"
    finally:
        with WriteSession.begin() as s:
            s.execute(update(SignatureRow).where(SignatureRow.batch_id == b014).values(manifest_json=original))


def test_a_manifest_signed_with_the_stub_is_refused_clearly():
    stub_manifest = {"batch_id": "B-1", "generator": "services/report/stub.py (STUB)", "flags": []}
    with pytest.raises(DomainError) as e:
        _render(stub_manifest)
    assert e.value.code.value == "BAD_SHAPE" and "scanned" in e.value.details["missing"]


# ---- refusals -----------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["open", "complete"])
def test_an_unsigned_batch_is_refused(status):
    bid = f"B-RB-{status}"
    testing.make_open_batch(bid, unit_id="U-RB", product_id="P-RB", size=2)
    append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-0001"), f"idem-{bid}")
    with WriteSession.begin() as s:
        s.execute(update(Batch).where(Batch.batch_id == bid).values(status=status))
    with pytest.raises(DomainError) as e:
        builder.build(bid)
    assert e.value.code.value == "BAD_TRANSITION"


def test_unknown_batch_is_not_found():
    with pytest.raises(DomainError) as e:
        builder.build("B-NOPE")
    assert e.value.code.value == "NOT_FOUND"


@pytest.mark.parametrize("bad", ["../x", "B 1", "", None])
def test_unsafe_batch_ids_are_refused(bad):
    with pytest.raises(DomainError) as e:
        builder.build(bad)
    assert e.value.code.value == "BAD_SHAPE"


@pytest.mark.parametrize("root, fp", [("AB" * 32, FP), (H64, FP.lower()), (H64[:-1], FP),
                                      (H64 + '"><script>', FP)])
def test_verifier_link_only_from_well_formed_hex(root, fp):
    with pytest.raises(DomainError) as e:
        builder.verifier_url(root, fp)
    assert e.value.code.value == "BAD_SHAPE"


def test_verifier_link_uses_the_verifier_url_setting(monkeypatch):
    from backend.app.config import get_settings

    s = get_settings()
    monkeypatch.setattr(s, "VERIFIER_URL", "")
    monkeypatch.setattr(s, "PUBLIC_BASE_URL", "https://console.example/")
    assert builder.verifier_url(H64, FP) == f"https://console.example/verifier/index.html#root={H64}&fp={FP}"
    # R-24: a separately hosted page; any fragment already on the setting is replaced
    monkeypatch.setattr(s, "VERIFIER_URL", "https://verify.example/check.html#old")
    assert builder.verifier_url(H64, FP) == f"https://verify.example/check.html#root={H64}&fp={FP}"


# ---- page content rules (rendered directly) -----------------------------------------------

def test_zero_fails_says_no_defects_detected_within_scope(signed):
    html = _render(_clean(signed["manifest"]))
    assert "No defects detected within scope" in html and "READY TO DISPATCH" in html
    assert "No audit flags." in html


def test_with_fails_the_clean_wording_is_absent(page):
    assert "No defects detected within scope" not in page


def test_unseeded_batch_has_no_seeded_banner(signed):
    assert "SEEDED DEMO DATA" not in _render(_clean(signed["manifest"]))


def test_coverage_wording_follows_the_manifest(signed):
    html = _render(_clean(signed["manifest"], scanned=40, batch_size=100, coverage="0.400000"))
    assert "40 of 100 items inspected" in html and "coverage 40.0%" in html
    assert "all items" not in html.lower()


def test_text_from_the_data_is_escaped(signed):
    hostile = '<script>alert("x")</script>'
    html = _render(_clean(signed["manifest"], lot_id=hostile,
                          dispatch={"decision": "hold", "reasons": [hostile]}))
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_defect_types_without_a_rule_are_still_listed(signed):
    html = _render(_clean(signed["manifest"], fail=1, defect_mix={"edge_tear": 1}))
    assert re.search(r"<td>edge_tear</td><td>no rule</td>", html)


def test_jinja2_and_segno_are_imported_inside_functions():
    tree = ast.parse(Path(builder.__file__).read_text(encoding="utf-8"))
    top = {a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names}
    top |= {n.module for n in tree.body if isinstance(n, ast.ImportFrom)}
    assert not {"jinja2", "segno"} & {m.split(".")[0] for m in top if m}
