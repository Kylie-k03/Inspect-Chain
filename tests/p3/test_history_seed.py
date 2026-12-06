"""services/history/seed.py, scripts/seed_history.py, eval/history (P3 Task 9): seeded history.

The seeded bundles are built ONCE per test session (a second build only proves byte-identical
output). Done when: the chart shows the planted events (model change, rule change, a short
stain rise, exactly one out-of-limit H- batch in month 11, outside the pm-3 baseline), B-014 signals too, every row is seeded.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select

from backend.app.config import get_settings
from backend.app.db.models_buyer import BatchStatsRow, HistoryImport
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.services.history import seed
from backend.app.services.history.spc import ChartRow, pchart
from backend.app.services.trust.bundle_verify import verify_bundle
from backend.app.services.trust.testing import ensure_tables

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SCRIPT = _load("seed_history_script_test", ROOT / "scripts" / "seed_history.py")
EXPECTED = json.loads((ROOT / "verifier" / "sample_bundle" / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    first = SCRIPT.build_bundles(tmp_path_factory.mktemp("history_seed_a"))
    second = SCRIPT.build_bundles(tmp_path_factory.mktemp("history_seed_b"))  # determinism only
    return first, second


@pytest.fixture(scope="session")
def bundles(built):
    return built[0]


@pytest.fixture(scope="session")
def rows(bundles):
    from backend.app.services.history.stats import build_stats
    from backend.app.services.trust.canonical import sha256_hex

    return [build_stats(json.loads(sb.path.read_bytes()), sha256_hex(sb.path.read_bytes())) for sb in bundles]


@pytest.fixture(scope="session")
def chart(rows):
    return pchart([ChartRow(r.batch_id, r.signed_at, r.scanned, r.fail, r.seeded, r.model_version,
                            r.rule_set_version) for r in rows])


def history_ids(bundles):
    return [b.batch_id for b in bundles if b.batch_id.startswith("H-")]


# ---- the bundles ----------------------------------------------------------------------------

def test_the_output_is_byte_identical_on_every_run(built):
    first, second = built
    assert [b.batch_id for b in first] == [b.batch_id for b in second]
    for a, b in zip(first, second):
        assert a.path.read_bytes() == b.path.read_bytes() and a.root == b.root, a.batch_id


def test_eleven_months_of_about_four_batches_then_b014(bundles):
    ids = history_ids(bundles)
    assert len(ids) == 44 and bundles[-1].batch_id == "B-014"
    months = sorted({i.split("-")[1] for i in ids})
    assert months == ["202512"] + [f"2026{m:02d}" for m in range(1, 11)]
    plan = seed.plan()
    assert all(80 <= b.size <= 200 for b in plan)


def test_every_bundle_verifies_with_its_built_root_and_the_demo_key(bundles):
    fp = SCRIPT.demo_key_fingerprint()
    assert fp == EXPECTED["owner_fingerprint"]  # derived from seed_demo's key, agrees with its output
    for sb in bundles:
        bundle = json.loads(sb.path.read_bytes())
        assert verify_bundle(bundle, buyer_root=sb.root, expected_fingerprint=fp).ok, sb.batch_id


def test_every_row_is_seeded(rows):
    assert len(rows) == 45 and all(r.seeded for r in rows)


def test_the_illustration_rates(rows):
    pm2 = [r for r in rows if r.model_version == "pm-2"]
    pm3 = [r for r in rows if r.model_version == "pm-3" and r.batch_id.startswith("H-")]
    rate = lambda rs: sum(r.fail for r in rs) / sum(r.scanned for r in rs)  # noqa: E731 (test-only float)
    assert 0.025 < rate(pm2) < 0.035 and 0.015 < rate(pm3) < 0.030


# ---- the planted events -----------------------------------------------------------------------

def test_the_model_and_rule_changes_are_annotated(chart):
    assert [(a.kind, a.at_batch_id, a.from_version, a.to_version) for a in chart.annotations] == [
        ("rules", "H-202603-1", "v2", "v3"),  # month 4
        ("model", "H-202605-1", "pm-2", "pm-3"),  # month 6
    ]
    assert [(s.model_version, s.provisional, s.baseline_batches) for s in chart.segments] == \
        [("pm-2", False, 20), ("pm-3", False, 20)]


def test_the_short_stain_rise_is_visible_and_inside_the_limits(rows, chart):
    rise = {"H-202607-1", "H-202607-2", "H-202607-3"}  # month 8
    history = [r for r in rows if r.batch_id.startswith("H-")]
    by_month: dict[str, int] = {}
    for r in history:
        month = r.batch_id.split("-")[1]
        by_month[month] = by_month.get(month, 0) + r.defect_mix.get("stain", 0)
    assert by_month["202607"] == 12 and by_month["202607"] > 2 * max(v for m, v in by_month.items() if m != "202607")
    # the only run of three consecutive batches with at least 3 stains each
    runs = [tuple(r.batch_id for r in history[i:i + 3]) for i in range(len(history) - 2)
            if all(r.defect_mix.get("stain", 0) >= 3 for r in history[i:i + 3])]
    assert runs == [tuple(sorted(rise))]
    assert not any(p.signal for p in chart.points if p.batch_id in rise)


def test_exactly_one_history_batch_is_out_of_limit(chart):
    signals = [p for p in chart.points if p.signal and p.batch_id.startswith("H-")]
    assert [(p.batch_id, p.fail, p.scanned, p.p, p.ucl) for p in signals] == \
        [("H-202610-2", 9, 99, "0.090909", "0.066056")]  # month 11


def test_the_planted_batch_is_outside_the_pm3_baseline_window(chart):
    pm3 = [p for p in chart.points if p.model_version == "pm-3"]
    baseline = [p.batch_id for p in pm3[:chart.baseline_n]]
    assert (baseline[0], baseline[-1]) == ("H-202605-1", "H-202609-4")  # months 6-10
    assert "H-202610-2" not in baseline and "B-014" not in baseline
    assert not any(p.signal for p in pm3 if p.batch_id in baseline)


def test_b014_signals_too(chart):
    b014 = next(p for p in chart.points if p.batch_id == "B-014")
    seg = chart.segments[b014.segment]
    assert (b014.model_version, b014.p, b014.ucl, b014.signal) == ("pm-3", "0.100000", "0.065834", True)
    assert (seg.model_version, seg.centre, seg.baseline_batches, seg.from_batch) == \
        ("pm-3", "0.021914", 20, "H-202605-1")


# ---- importing --------------------------------------------------------------------------------

@pytest.fixture
def clean(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "DATA_DIR", tmp_path / "data")
    ensure_tables()
    with WriteSession.begin() as s:
        s.execute(delete(BatchStatsRow))
        s.execute(delete(HistoryImport))


def _counts():
    with SessionLocal() as s:
        return (s.scalar(select(func.count()).select_from(BatchStatsRow)),
                s.scalar(select(func.count()).select_from(HistoryImport)))


def test_no_signing_code_inside_the_app():
    src = (ROOT / "backend" / "app" / "services" / "history" / "seed.py").read_text(encoding="utf-8")
    assert "signing" not in src.split('"""', 2)[2] and "sign_covers" not in src and "demo_private_key" not in src


def test_seed_history_imports_every_bundle_once(clean, bundles):
    stats = SCRIPT.seed_history(bundles=bundles)
    assert len(stats) == 45 and _counts() == (45, 45)
    with SessionLocal() as s:
        assert all(r.seeded and r.unit_id == "U-01" for r in s.scalars(select(BatchStatsRow)))
    SCRIPT.seed_history(bundles=bundles)  # again: nothing new
    assert _counts() == (45, 45)


def test_seed_history_writes_under_data_dir_not_the_repo(clean, bundles, monkeypatch):
    seen = []
    monkeypatch.setattr(SCRIPT, "build_bundles", lambda out: seen.append(out) or bundles)
    SCRIPT.seed_history()
    assert seen == [get_settings().DATA_DIR / "history_seed"]
    assert not (ROOT / "history_seed").exists() and not (ROOT / "data" / "history_seed" / "H-202512-1.json").exists() \
        or get_settings().DATA_DIR != ROOT / "data"


# ---- eval/history ------------------------------------------------------------------------------

def test_chart_check_md_is_up_to_date(rows, monkeypatch):
    mod = _load("chart_check", ROOT / "eval" / "history" / "chart_check.py")
    script = mod._seed_script()
    monkeypatch.setattr(script, "seed_rows", lambda out_dir: rows)  # reuse the session's build
    monkeypatch.setattr(mod, "_seed_script", lambda: script)
    text = mod.render()
    assert (ROOT / "eval" / "history" / "chart_check.md").read_text(encoding="utf-8") == text
    assert "SEEDED" in text and "| H-202610-2 | pm-3 | 99 | 9 | 0.090909 | 0.066056 | 0.021914 |" in text
    assert "| B-014 | pm-3 | 100 | 10 | 0.100000 | 0.065834 | 0.021914 |" in text
    assert mod.main(["--check"]) == 0
