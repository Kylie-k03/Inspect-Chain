"""workers/alert_worker.py (P3 Task 7): mid-shift alerts over a rolling window.

One test per spec "Cases that break", plus the Done-when on seeded B-014: exactly two alerts,
the defect rate at seq 29 and op3's override rate at seq 38, each once.
"""

from __future__ import annotations

import importlib.util
import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, func, select

from backend.app.db.models_buyer import Alert
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.services.trust.append import records_for_batch
from backend.app.services.trust.testing import ensure_tables
from backend.app.workers import alert_worker as aw
from tests.fixtures import draft, sha

ROOT = Path(__file__).resolve().parents[2]
B014 = "B-014"
SIX = re.compile(r"^\d+\.\d{6}$")
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
CFG = aw.AlertConfig()


def rec(i: int, op: str = "op1", ai: str = "pass", final: str | None = None, overridden: bool = False,
        gate_fail: bool = False, batch_id: str = "B-T") -> dict:
    """One record as records_for_batch returns it (timestamp included)."""
    final = final or ("pass" if overridden and ai == "fail" else ai if ai != "unsure" else "pass")
    over = {"operator_id": op, "decision": final, "reason": "x"} if overridden or ai == "unsure" else None
    return draft(serial_id=f"T-{i:04d}", batch_id=batch_id, operator_id=op, ai_verdict=ai,
                 final_verdict=final, human_override=over, image_sha256_full=sha(f"t{i}"),
                 gate_results={"sharpness": "fail" if gate_fail else "pass"},
                 timestamp=f"2026-11-26T09:{i // 60:02d}:{i % 60:02d}.000Z")


def clean(n: int, start: int = 0, ops=("op1", "op2", "op3")) -> list[dict]:
    return [rec(start + i, op=ops[(start + i) % len(ops)]) for i in range(n)]


def kinds(alerts) -> list[tuple]:
    return [(a.alert_type, a.operator_id, a.window_end_seq) for a in alerts]


# ---- spec "Cases that break" -------------------------------------------------------------

def test_a_window_of_two_scans_raises_nothing():
    two = [rec(0, ai="fail", final="fail"), rec(1, ai="unsure", gate_fail=True)]  # 100% everything
    assert aw.replay(two, CFG) == []
    assert aw.evaluate(aw.Window(two, 0, []), CFG, aw.AlertState()) == []


def test_an_operator_with_three_scans_is_never_flagged_at_100_percent():
    recs = clean(30, ops=("op1", "op2"))
    for i in (5, 15, 25):  # op9 has 3 scans, 3 AI FAIL calls, all overridden: 100%
        recs[i] = rec(i, op="op9", ai="fail", overridden=True)
    assert [a for a in aw.replay(recs, CFG) if a.alert_type == aw.OVERRIDE_RATE] == []


def test_an_operator_needs_three_ai_fail_calls_too():
    recs = clean(30, ops=("op1", "op2", "op3"))  # op3 has 10 scans
    for i in (2, 5):  # 2 of 2 AI FAIL calls overridden: still too few calls to rate
        recs[i] = rec(i, op="op3", ai="fail", overridden=True)
    assert [a for a in aw.replay(recs, CFG) if a.alert_type == aw.OVERRIDE_RATE] == []
    recs[8] = rec(8, op="op3", ai="fail", final="fail")  # third call: 2 of 3 = 0.666667
    over = [a for a in aw.replay(recs, CFG) if a.alert_type == aw.OVERRIDE_RATE]
    assert [(a.operator_id, a.value, a.count, a.of) for a in over] == [("op3", "0.666667", 2, 3)]


def test_the_same_alert_is_not_raised_on_every_scan():
    recs = [rec(i, ai="fail", final="fail") if i % 5 == 0 else rec(i) for i in range(90)]  # 20% all along
    defects = [a for a in aw.replay(recs, CFG) if a.alert_type == aw.DEFECT_RATE]
    assert [a.window_end_seq for a in defects] == [29]  # later windows: baseline 20%, threshold 40%
    assert len({a.dedupe_key for a in defects}) == len(defects)


def test_the_cooldown_allows_a_new_alert_one_window_later():
    state = aw.AlertState()
    bad = [rec(i, ai="fail", final="fail") for i in range(30)]
    first = aw.evaluate(aw.Window(bad, 0, []), CFG, state)
    assert aw.DEFECT_RATE in [a.alert_type for a in first]
    assert aw.evaluate(aw.Window(bad, 29, []), CFG, state) == []  # 29 scans later: cooled down? no
    again = aw.evaluate(aw.Window(bad, 30, []), CFG, state)  # 30 scans later: yes
    assert aw.DEFECT_RATE in [a.alert_type for a in again]


def test_a_zero_baseline_uses_the_floor_so_one_defect_is_not_an_alert():
    one = clean(30)
    one[10] = rec(10, ai="fail", final="fail")  # 1 of 30 = 0.033333, baseline 0: floor 0.02 x 2 = 0.04
    assert aw.replay(one, CFG) == []
    two = list(one)
    two[20] = rec(20, ai="fail", final="fail")  # 2 of 30 = 0.066667 > 0.04
    assert kinds(aw.replay(two, CFG)) == [(aw.DEFECT_RATE, None, 29)]


def test_alerts_use_the_final_verdict_never_the_ai_verdict():
    recs = clean(30)
    for i in range(0, 30, 3):  # 10 AI FAIL calls, all overridden to PASS by op1: no defect
        recs[i] = rec(i, op="op1", ai="fail", overridden=True)
    types = [a.alert_type for a in aw.replay(recs, CFG)]
    assert aw.DEFECT_RATE not in types and aw.OVERRIDE_RATE in types


def test_overrides_are_counted_by_the_shared_is_override(monkeypatch):
    from backend.app.services.report import manifest_builder

    assert aw.is_override is manifest_builder.is_override
    seen = []
    monkeypatch.setattr(aw, "is_override", lambda r: seen.append(r["serial_id"]) or False)
    recs = clean(30)
    for i in range(0, 30, 3):
        recs[i] = rec(i, op="op1", ai="fail", overridden=True)
    assert [a for a in aw.replay(recs, CFG) if a.alert_type == aw.OVERRIDE_RATE] == []
    assert seen  # the replacement was the one consulted


def test_a_rate_equal_to_k_times_a_repeating_baseline_is_not_above_it():
    """Baseline 2/30 (0.0666...); threshold 4/30. A window of 4 of 30 must NOT fire: with
    division at 28 digits the comparison could go either way."""
    prior = clean(30)
    prior[3], prior[13] = rec(3, ai="fail", final="fail"), rec(13, ai="fail", final="fail")
    window = clean(30, start=30)
    for i in (0, 7, 14, 21):
        window[i] = rec(30 + i, ai="fail", final="fail")
    assert aw.evaluate(aw.Window(window, 30, prior), CFG, aw.AlertState()) == []
    window[28] = rec(58, ai="fail", final="fail")  # 5 of 30: above
    assert kinds(aw.evaluate(aw.Window(window, 30, prior), CFG, aw.AlertState())) == [(aw.DEFECT_RATE, None, 59)]


def test_values_are_six_decimal_strings_and_thresholds_are_exact():
    recs = clean(30)
    for i in (1, 11, 21):
        recs[i] = rec(i, ai="fail", final="fail")
    (a,) = aw.replay(recs, CFG)
    assert a.value == "0.100000" and isinstance(a.value, str) and SIX.match(a.value)
    # exactly at the threshold is not above it: 3 of 30 = 0.1 with a limit of 0.100000
    assert aw.replay(recs, replace(CFG, buyer_max_defect_rate=Decimal("0.100000"))) == []
    assert all(isinstance(getattr(CFG, f), Decimal) for f in
               ("k", "defect_rate_floor", "override_rate_floor", "unsure_rate_floor", "gate_failure_rate_floor"))


def test_the_buyer_limit_raises_the_defect_threshold():
    recs = clean(30)
    for i in (1, 11, 21):  # 0.100000: above 0.04, not above a 0.150000 buyer limit
        recs[i] = rec(i, ai="fail", final="fail")
    assert aw.replay(recs, replace(CFG, buyer_max_defect_rate=Decimal("0.150000"))) == []


def test_unsure_and_gate_failure_rates():
    recs = clean(30)
    for i in range(0, 30, 6):  # 5 of 30 = 0.166667 > 0.15 floor
        recs[i] = rec(i, ai="unsure")
    recs[1] = rec(1, gate_fail=True)  # 1 of 30 = 0.033333: not above the 0.05 floor
    assert kinds(aw.replay(recs, CFG)) == [(aw.UNSURE_RATE, None, 29)]
    recs[7] = rec(7, gate_fail=True)  # 2 of 30 = 0.066667 > 0.05
    assert kinds(aw.replay(recs, CFG)) == [(aw.UNSURE_RATE, None, 29), (aw.GATE_FAILURE_RATE, None, 29)]


def test_four_unsure_in_thirty_is_below_the_floor():
    recs = clean(30)
    for i in range(0, 30, 8):  # 4 of 30 = 0.133333: B-014's worst window, not an alert
        recs[i] = rec(i, ai="unsure")
    assert aw.replay(recs, CFG) == []


def test_config_defaults_and_optional_settings(monkeypatch):
    cfg = aw.config()
    assert (cfg.window_scans, cfg.min_scans, cfg.cooldown_scans) == (30, 30, 30)
    assert (cfg.min_op_scans, cfg.min_op_ai_fail_calls) == (8, 3)
    assert cfg.unsure_rate_floor == Decimal("0.150000") and cfg.buyer_max_defect_rate is None
    monkeypatch.setattr(aw, "get_settings", lambda: SimpleNamespace(ALERT_WINDOW_SCANS="10",
                                                                    ALERT_UNSURE_RATE_FLOOR="0.200000"))
    cfg = aw.config("0.050000")
    assert (cfg.window_scans, cfg.min_scans, cfg.cooldown_scans) == (10, 10, 10) and cfg.unsure_rate_floor == Decimal("0.200000")
    assert cfg.buyer_max_defect_rate == Decimal("0.050000")
    # R-30: ALERT_WINDOW_SCANS is a real setting with the agreed default
    from backend.app.config import Settings
    assert Settings().ALERT_WINDOW_SCANS == 30
    assert not hasattr(Settings(), "ALERT_MIN_SCANS") and not hasattr(Settings(), "ALERT_COOLDOWN_SECONDS")
    monkeypatch.setattr(aw, "get_settings", lambda: SimpleNamespace())
    assert aw.config() == aw.AlertConfig()
    monkeypatch.setattr(aw, "get_settings", lambda: SimpleNamespace(ALERT_K=2.0))
    with pytest.raises(TypeError):
        aw.config()


def test_alert_text_names_operators_by_id_only_and_has_no_banned_words():
    texts = [aw.detail(t, "op3", "0.666667", 9, 38) for t in
             (aw.DEFECT_RATE, aw.OVERRIDE_RATE, aw.UNSURE_RATE, aw.GATE_FAILURE_RATE)]
    assert texts[1] == "op3 changed 66.7% of their AI FAIL calls to PASS over scans 9-38."
    assert texts[0] == "Final FAIL rate was 66.7% over scans 9-38."
    assert not any(BANNED.search(t) for t in texts)


# ---- Done when: seeded B-014 ---------------------------------------------------------------

@pytest.fixture(scope="module")
def b014(tmp_path_factory) -> str:
    spec = importlib.util.spec_from_file_location("seed_demo_alerts", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(out_dir=tmp_path_factory.mktemp("seed"), load_db=True)
    return B014


@pytest.fixture(autouse=True)
def no_alerts():
    ensure_tables()
    with WriteSession.begin() as s:
        s.execute(delete(Alert))


def _rows(batch_id: str) -> int:
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(Alert).where(Alert.batch_id == batch_id))


def test_b014_raises_the_defect_and_op3_override_alerts_once_each(b014):
    out = aw.alerts_for(b014)
    assert [(a.alert_type, a.operator_id, a.window_start_seq, a.window_end_seq, a.value) for a in out] == [
        (aw.DEFECT_RATE, None, 0, 29, "0.066667"),
        (aw.OVERRIDE_RATE, "op3", 9, 38, "0.666667"),
    ]
    assert out[1].detail == "op3 changed 66.7% of their AI FAIL calls to PASS over scans 9-38."
    records = records_for_batch(b014)
    assert [a.created_at for a in out] == [records[29]["timestamp"], records[38]["timestamp"]]


def test_b014_raises_no_unsure_or_gate_alert(b014):
    types = {a.alert_type for a in aw.alerts_for(b014)}
    assert aw.UNSURE_RATE not in types and aw.GATE_FAILURE_RATE not in types


def test_b014_small_window_raises_nothing(b014):
    records = records_for_batch(b014)
    assert aw.replay(records[:2], CFG) == []
    assert aw.replay(records[:29], CFG) == []  # one scan short of a full window


def test_b014_the_cooldown_and_dedupe_key_prevent_repeats(b014):
    first = aw.alerts_for(b014)
    assert _rows(b014) == 2
    for _ in range(3):  # every dashboard poll replays the whole batch
        assert aw.alerts_for(b014) == first
    assert _rows(b014) == 2
    keys = {a.dedupe_key for a in aw.replay(records_for_batch(b014), aw.config("0.050000"))}
    assert keys == {f"{b014}:defect_rate:-:29", f"{b014}:override_rate:op3:38"}


def test_b014_a_review_does_not_change_the_records(b014):
    before = records_for_batch(b014)
    aw.alerts_for(b014)
    assert records_for_batch(b014) == before


def test_stored_values_are_strings_never_floats(b014):
    aw.alerts_for(b014)
    with SessionLocal() as s:
        rows = list(s.scalars(select(Alert)))
    assert rows and all(isinstance(r.value, str) and SIX.match(r.value) for r in rows)
    assert all(r.unit_id == "U-01" for r in rows)
