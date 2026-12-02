"""Bundle export, the Python verifier, and the static page (P2 Task 9).

The JS verifier and the Python verifier must agree on every bundle: same check ids, statuses,
failed record and label.
"""

from __future__ import annotations

import copy
import importlib.util
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from backend.app.services.trust import bundle as bundle_mod
from backend.app.services.trust import testing
from backend.app.services.trust.bundle_verify import ratio6, verify_bundle
from tests.p2.test_signoff import OWNER_A, _amend, _sign, env  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "verifier" / "sample_bundle"
EXPECTED = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))
BUYER = {"buyer_root": EXPECTED["buyer_held_root"], "expected_fingerprint": EXPECTED["owner_fingerprint"]}
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node.js not installed")


def sample(name: str) -> dict:
    return json.loads((SAMPLES / name).read_text(encoding="utf-8"))


def statuses(report) -> dict:
    return {c.id: c.status for c in report.checks}


# ---- the built page -----------------------------------------------------------------------

def test_built_page_is_up_to_date():
    spec = importlib.util.spec_from_file_location("bv", ROOT / "scripts" / "build_verifier.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    committed = (ROOT / "verifier" / "index.html").read_text(encoding="utf-8")
    assert mod.build() == committed, "run: python scripts/build_verifier.py"


def test_page_has_no_forbidden_wording_or_remote_resources():
    html = (ROOT / "verifier" / "index.html").read_text(encoding="utf-8").lower()
    for word in ("verified", "certified", "immutable", "defect-free"):
        assert word not in html
    # works offline: nothing is loaded or sent anywhere (URLs inside comments are fine)
    for loader in ('src="http', "src='http", 'href="http', "<link", "fetch(", "xmlhttprequest",
                   "import(", "websocket", "sendbeacon"):
        assert loader not in html, loader


@needs_node
def test_node_verifier_suite():
    r = subprocess.run([NODE, str(ROOT / "verifier" / "tests" / "verify.test.mjs")],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


# ---- the Python verifier on the sample bundles --------------------------------------------

def test_sample_bundle_passes_all_five_checks():
    r = verify_bundle(sample("bundle.json"), **BUYER)
    assert r.ok and r.label == "Records Intact"
    assert statuses(r) == dict.fromkeys(["records", "chain", "signature", "manifest", "buyer"], "pass")
    assert len(r.flags) == 5 and any("image hashes were not checked" in n for n in r.notes)


def test_edited_copy_fails_at_the_right_record():
    r = verify_bundle(sample("bundle_tampered.json"), **BUYER)
    exp = EXPECTED["bundle_tampered.json"]
    assert not r.ok and r.status("chain") == "fail"
    assert (r.failed_index, r.failed_serial) == (exp["failed_index"], exp["serial_id"])


def test_resigned_copy_fails_only_against_the_buyer_root():
    assert verify_bundle(sample("bundle_resigned.json")).ok  # internally consistent
    r = verify_bundle(sample("bundle_resigned.json"), **BUYER)
    assert not r.ok and r.status("buyer") == "fail" and r.status("signature") == "pass"


def test_ratio6_matches_python_decimal_formatting():
    from decimal import Decimal

    from backend.app.schemas.common import fmt6
    for num, den in [(1, 3), (2, 3), (10, 100), (7, 9), (1, 8_000_000), (3, 2_000_000), (5, 5)]:
        assert ratio6(num, den) == fmt6(Decimal(num) / Decimal(den))


# ---- JS and Python agree ------------------------------------------------------------------

def _variants() -> list[dict]:
    base = sample("bundle.json")
    cases = [
        {"bundle": base, "buyerRoot": BUYER["buyer_root"], "expectedFingerprint": BUYER["expected_fingerprint"]},
        {"bundle": base},
        {"bundle": sample("bundle_tampered.json"), "buyerRoot": BUYER["buyer_root"]},
        {"bundle": sample("bundle_resigned.json")},
        {"bundle": sample("bundle_resigned.json"), "buyerRoot": BUYER["buyer_root"]},
        {"bundle": sample("bundle_resigned.json"), "expectedFingerprint": BUYER["expected_fingerprint"]},
        {"bundle": {"not": "a bundle"}},
    ]
    edits = [
        lambda b: b["records"][99].update(detector_score="0.999999"),
        lambda b: b["records"][3].update(detector_score=0.5),
        lambda b: b["records"].pop(7),
        lambda b: b["records"].insert(4, copy.deepcopy(b["records"][4])),
        lambda b: b["records"][0].update(prev_record_hash="1" * 64),
        lambda b: b["signature"].update(value="0" * 128),
        lambda b: b["signature"].update(fingerprint="ABCDEF0123456789"),
        lambda b: b["signature"]["covers"].update(lot="LOT-X"),
        lambda b: b["manifest"].update(lot_id="LOT-X"),
        lambda b: b["report_manifest"].update(fail=9),
        lambda b: b["report_manifest"].update(note="added after signing"),
        lambda b: b["rules"]["rules"][0].update(max_area_pct="9.000000"),
        lambda b: b.update(review={"summary": "advisory"}),
    ]
    for edit in edits:
        b = copy.deepcopy(base)
        edit(b)
        cases.append({"bundle": b, "buyerRoot": BUYER["buyer_root"]})
    return cases


@needs_node
def test_javascript_and_python_agree_on_every_case():
    cases = _variants()
    r = subprocess.run([NODE, str(ROOT / "verifier" / "tests" / "summarize.mjs")],
                       input=json.dumps(cases), capture_output=True, text=True, encoding="utf-8",
                       timeout=120)
    assert r.returncode == 0, r.stderr
    js = json.loads(r.stdout)
    for i, (case, j) in enumerate(zip(cases, js)):
        py = verify_bundle(case["bundle"], case.get("buyerRoot", ""), case.get("expectedFingerprint", ""))
        mine = {"ok": py.ok, "label": py.label, "failedIndex": py.failed_index, "checks": statuses(py)}
        assert mine == j, f"case {i}: python {mine} != js {j}"


# ---- export from the database -------------------------------------------------------------

def test_signed_batch_exports_a_bundle_both_verifiers_accept(world, env, tmp_path):
    out = _sign(world).json()
    folder = bundle_mod.export_bundle("B-S", tmp_path / "x")
    b = json.loads((folder / "bundle.json").read_text(encoding="utf-8"))
    r = verify_bundle(b, buyer_root=out["signature"]["covers"]["root"],
                      expected_fingerprint=out["signature"]["fingerprint"])
    assert r.ok, [c.detail for c in r.checks if c.status == "fail"]
    assert b["manifest"]["record_count"] == 3 and b["rescan_config"]["shipped_scores"]["count"] == 3
    if NODE:
        js = subprocess.run([NODE, str(ROOT / "verifier" / "tests" / "summarize.mjs")],
                            input=json.dumps([{"bundle": b, "buyerRoot": out["signature"]["covers"]["root"]}]),
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert json.loads(js.stdout)[0]["ok"] is True


def test_a_stub_manifest_without_counts_signs_and_exports(world, env, tmp_path, monkeypatch):
    """P3's report/stub.py: fixed manifest, batch_id + flags, no counts. Counts are only checked
    when present, so the bundle must still export and pass both verifiers."""
    from backend.app.services import report

    stub = lambda b: {"batch_id": b, "flags": [], "stub": True, "generator": "services/report/stub.py"}  # noqa: E731
    monkeypatch.setattr(report, "manifest", stub)
    out = _sign(world)
    assert out.status_code == 200, out.text
    folder = bundle_mod.export_bundle("B-S", tmp_path / "stub")
    b = json.loads((folder / "bundle.json").read_text(encoding="utf-8"))
    assert b["report_manifest"] == stub("B-S")
    r = verify_bundle(b, buyer_root=out.json()["signature"]["covers"]["root"])
    assert r.ok and statuses(r)["manifest"] == "pass"
    if NODE:
        js = subprocess.run([NODE, str(ROOT / "verifier" / "tests" / "summarize.mjs")],
                            input=json.dumps([{"bundle": b}]), capture_output=True, text=True,
                            encoding="utf-8", timeout=60)
        assert json.loads(js.stdout)[0]["ok"] is True


def test_demo_manifest_counts_every_unsure_like_the_verifier():
    spec = importlib.util.spec_from_file_location("seed_demo_mod", ROOT / "scripts" / "seed_demo.py")
    seed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed)
    import random

    records = copy.deepcopy(seed.build_records(random.Random(14)))
    unsure = next(r for r in records if r["ai_verdict"] == "unsure")
    unsure["human_override"] = None  # an UNSURE record without an override
    from backend.app.services.trust.bundle_verify import recompute_counts
    m = seed.demo_manifest(records, "0" * 64)
    assert m["unsure_resolved"] == recompute_counts(records)["unsure_resolved"]


def test_zip_is_deterministic_and_complete(world, env, tmp_path):
    _sign(world)
    a = (bundle_mod.export_bundle("B-S", tmp_path / "a") / "bundle.zip").read_bytes()
    b = (bundle_mod.export_bundle("B-S", tmp_path / "b") / "bundle.zip").read_bytes()
    assert a == b
    names = set(zipfile.ZipFile(io.BytesIO(a)).namelist())
    assert names == {"bundle.json", "manifest.json", "records.json", "signature.json", "rules.json",
                     "report_manifest.json", "rescan_config.json", "amendments.json", "README.txt"}


def test_amendments_travel_in_the_bundle_and_verify(world, env):
    _sign(world)
    _amend(world)
    b = bundle_mod.build_bundle("B-S")
    assert len(b["amendments"]) == 1
    r = verify_bundle(b)
    assert r.ok and r.status("amendments") == "pass"
    b["amendments"][0]["record"]["reason"] = "rewritten later"
    assert verify_bundle(b).status("amendments") == "fail"


def test_unsigned_batch_is_not_exported(world, env):
    r = world.client.get("/batches/B-S/bundle", headers=world.auth("A_owner"))
    assert r.status_code == 409


def test_a_tampered_database_is_never_exported(world, env):
    _sign(world)
    from backend.app.db.models_core import Scan
    from backend.app.db.session import WriteSession
    with WriteSession.begin() as s:
        row = s.query(Scan).filter(Scan.batch_id == "B-S", Scan.seq == 0).one()
        row.record_json = row.record_json.replace('"op3"', '"op9"')
    r = world.client.get("/batches/B-S/bundle", headers=world.auth("A_owner"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "VERIFY_FAILED"


def test_download_routes(world, env):
    out = _sign(world, buyer_email="qa@buyer.example").json()
    buyer = {"Authorization": f"Bearer {out['buyer_link']['token']}"}
    r = world.client.get("/batches/B-S/bundle", headers=buyer)
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert verify_bundle(r.json(), buyer_root=out["signature"]["covers"]["root"]).ok
    z = world.client.get("/batches/B-S/bundle.zip", headers=world.auth("A_operator"))
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    assert world.client.get("/batches/B-S/bundle", headers=world.auth("B_owner")).status_code == 404
    assert world.client.get("/batches/B-S/bundle", headers=world.auth("A_buyer")).status_code == 404


def test_seeded_batch_exports_from_the_database(world):
    spec = importlib.util.spec_from_file_location("seed_demo", ROOT / "scripts" / "seed_demo.py")
    seed = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed)
    testing.wipe()
    seed.load_into_db(seed.build_all()["bundle.json"])
    b = bundle_mod.build_bundle("B-014")
    r = verify_bundle(b, **BUYER)
    assert r.ok and r.tip == EXPECTED["buyer_held_root"]
