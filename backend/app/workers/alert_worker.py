"""Mid-shift alerts: plain rules over a rolling window of recent scans. Owner: P3. P3 Task 7.
No LLM, no Lyzr.

alerts_for(batch_id) -> list[AlertOut]     load, replay, store new alerts, return all stored

The window is the last N records in chain order (Scan.seq, as records_for_batch returns them).
replay() evaluates the batch at every position, so the result depends only on the records and
the config: evaluating again (every dashboard poll) finds the same alerts, and the unique
(unit_id, dedupe_key) of the alerts table stores each one once.

State between evaluations is derived, not stored:
  * baseline: the rate over the batch's scans before the window (only with at least
    min_scans of them; otherwise 0), never below the rule's floor
  * cooldown: counted in scans. A rule (and operator) fires again only cooldown_scans after
    it last fired, so a sustained problem gives one alert per window, not one per scan
created_at is the timestamp of the scan that triggered the alert: when it happened mid-shift.

Counting is shared, never re-implemented: defects use final_verdict (never ai_verdict),
overrides use manifest_builder.is_override(), stored values use ratio6 (six decimals, exact
integers). Thresholds are exact ratios compared by cross-multiplication (Decimal and int,
no division, no rounding, no floats).

P2's config.py has ALERT_MIN_SCANS (20) and ALERT_COOLDOWN_SECONDS (600). They are NOT read:
the approved design needs a full 30-scan window and a cooldown counted in scans (a replay has
no wall clock). Request to P2 pending; until then the two settings do nothing here.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..db.models_buyer import Alert
from ..db.models_core import Batch
from ..db.session import SessionLocal, WriteSession
from ..schemas.common import SixDec
from ..schemas.rule_set import BuyerLimits
from ..services.report.manifest_builder import is_override
from ..services.rules.dispatch import pct
from ..services.trust.append import records_for_batch
from ..services.trust.bundle_verify import ratio6

Record = dict[str, Any]

DEFECT_RATE = "defect_rate"
OVERRIDE_RATE = "override_rate"
UNSURE_RATE = "unsure_rate"
GATE_FAILURE_RATE = "gate_failure_rate"


# ---- config -------------------------------------------------------------------------------

@dataclass(frozen=True)
class AlertConfig:
    window_scans: int = 30  # N: the rolling window is the last N scans
    min_scans: int = 30  # no rule runs on a window with fewer scans
    cooldown_scans: int = 30  # the same rule (and operator) fires again only after this many scans
    k: Decimal = Decimal("2")  # "high" means above k times the baseline
    defect_rate_floor: Decimal = Decimal("0.020000")
    override_rate_floor: Decimal = Decimal("0.300000")
    min_op_scans: int = 8  # an operator needs this many scans in the window ...
    min_op_ai_fail_calls: int = 3  # ... and this many AI FAIL calls to be rated at all
    unsure_rate_floor: Decimal = Decimal("0.150000")
    gate_failure_rate_floor: Decimal = Decimal("0.050000")
    buyer_max_defect_rate: Decimal | None = None  # from the batch's buyer limits, if set


_SETTING_NAMES = {  # optional settings, read with getattr like lyzr_client: config.py is P2's
    # min_scans and cooldown_scans are deliberately absent: P2's ALERT_MIN_SCANS and
    # ALERT_COOLDOWN_SECONDS mean something else (see the module docstring)
    "window_scans": "ALERT_WINDOW_SCANS", "k": "ALERT_K",
    "defect_rate_floor": "ALERT_DEFECT_RATE_FLOOR", "override_rate_floor": "ALERT_OVERRIDE_RATE_FLOOR",
    "min_op_scans": "ALERT_MIN_OP_SCANS", "min_op_ai_fail_calls": "ALERT_MIN_OP_AI_FAIL_CALLS",
    "unsure_rate_floor": "ALERT_UNSURE_RATE_FLOOR",
    "gate_failure_rate_floor": "ALERT_GATE_FAILURE_RATE_FLOOR",
}


def config(buyer_max_defect_rate: str | None = None) -> AlertConfig:
    """Defaults above, each overridable by an ALERT_* setting if P2 ever adds one."""
    settings, defaults, values = get_settings(), AlertConfig(), {}
    for name, setting in _SETTING_NAMES.items():
        default = getattr(defaults, name)
        value = getattr(settings, setting, None)
        if value is None:
            values[name] = default
        elif isinstance(value, float):
            raise TypeError(f"{setting} must be a decimal string, not a float")
        else:
            values[name] = int(value) if isinstance(default, int) else Decimal(str(value))
    if buyer_max_defect_rate is not None:
        values["buyer_max_defect_rate"] = Decimal(buyer_max_defect_rate)
    window = values.get("window_scans", defaults.window_scans)
    return AlertConfig(**values, min_scans=window, cooldown_scans=window)  # a full window, always


# ---- evaluation (pure) ----------------------------------------------------------------------

@dataclass(frozen=True)
class Window:
    records: list[Record]  # the last N records, chain order
    start_seq: int  # seq of records[0]
    prior: list[Record]  # the batch's records before the window (the baseline)

    @property
    def end_seq(self) -> int:
        return self.start_seq + len(self.records) - 1


@dataclass
class AlertState:
    last_raised: dict[tuple[str, str | None], int] = field(default_factory=dict)  # key -> end seq

    def cooldown_ok(self, key: tuple[str, str | None], end_seq: int, cfg: AlertConfig) -> bool:
        last = self.last_raised.get(key)
        return last is None or end_seq - last >= cfg.cooldown_scans


@dataclass(frozen=True)
class RaisedAlert:
    alert_type: str
    operator_id: str | None
    window_start_seq: int
    window_end_seq: int
    count: int
    of: int
    value: str  # ratio6(count, of)
    batch_id: str
    created_at: str  # timestamp of the triggering scan

    @property
    def dedupe_key(self) -> str:
        return f"{self.batch_id}:{self.alert_type}:{self.operator_id or '-'}:{self.window_end_seq}"


Ratio = tuple[Decimal, int]  # (numerator, denominator): an exact rate, never divided


def _ratio(num: Decimal | int, den: int = 1) -> Ratio:
    return Decimal(num), den


def _max(a: Ratio, b: Ratio) -> Ratio:
    return a if a[0] * b[1] >= b[0] * a[1] else b


def _times(k: Decimal, r: Ratio) -> Ratio:
    return k * r[0], r[1]


def _above(count: int, size: int, threshold: Ratio) -> bool:
    """count/size > threshold, exactly (cross-multiplied, no division, no rounding)."""
    return Decimal(count) * threshold[1] > threshold[0] * size


def _baseline(prior: list[Record], hit: Callable[[Record], bool], cfg: AlertConfig) -> Ratio:
    """The rate over the scans before the window, or 0 when there are fewer than min_scans."""
    if len(prior) < cfg.min_scans:
        return _ratio(0)
    return _ratio(sum(1 for r in prior if hit(r)), len(prior))


def is_final_fail(r: Record) -> bool:
    return r["final_verdict"] == "fail"  # final, never ai_verdict


def is_ai_unsure(r: Record) -> bool:
    return r["ai_verdict"] == "unsure"  # measures the AI itself, so ai_verdict is right here


def has_gate_failure(r: Record) -> bool:
    return "fail" in r["gate_results"].values()


def is_ai_fail_call(r: Record) -> bool:
    return r["ai_verdict"] == "fail"


def is_overridden_ai_fail(r: Record) -> bool:
    return r["ai_verdict"] == "fail" and is_override(r)


def evaluate(window: Window, cfg: AlertConfig, state: AlertState) -> list[RaisedAlert]:
    """The spec's evaluate(window, cfg, state): alerts for this window, cooldown applied.
    Updates state.last_raised for every alert it returns."""
    recs = window.records
    if len(recs) < cfg.min_scans:
        return []
    out: list[RaisedAlert] = []
    end = window.end_seq

    def raise_(alert_type: str, op: str | None, count: int, of: int) -> None:
        state.last_raised[(alert_type, op)] = end
        out.append(RaisedAlert(alert_type, op, window.start_seq, end, count, of, ratio6(count, of),
                               recs[-1]["batch_id"], recs[-1]["timestamp"]))

    def rate_rule(alert_type: str, hit: Callable[[Record], bool], threshold: Ratio) -> None:
        n = sum(1 for r in recs if hit(r))
        if _above(n, len(recs), threshold) and state.cooldown_ok((alert_type, None), end, cfg):
            raise_(alert_type, None, n, len(recs))

    # defect rate (spec pseudocode): above max(buyer limit, k x max(baseline, floor))
    base = _max(_baseline(window.prior, is_final_fail, cfg), _ratio(cfg.defect_rate_floor))
    threshold = _times(cfg.k, base)
    if cfg.buyer_max_defect_rate is not None:
        threshold = _max(_ratio(cfg.buyer_max_defect_rate), threshold)
    rate_rule(DEFECT_RATE, is_final_fail, threshold)

    by_op: dict[str, list[Record]] = defaultdict(list)
    for r in recs:
        by_op[r["operator_id"]].append(r)
    calls = {op: (sum(1 for r in rs if is_overridden_ai_fail(r)), sum(1 for r in rs if is_ai_fail_call(r)))
             for op, rs in by_op.items()}
    for op in sorted(by_op):
        overridden, fail_calls = calls[op]
        if len(by_op[op]) < cfg.min_op_scans or fail_calls < cfg.min_op_ai_fail_calls:
            continue
        other_over = sum(c[0] for o, c in calls.items() if o != op)
        other_calls = sum(c[1] for o, c in calls.items() if o != op)
        others = _ratio(other_over, other_calls) if other_calls else _ratio(0)
        threshold = _max(_ratio(cfg.override_rate_floor), _times(cfg.k, others))  # pooled others
        if _above(overridden, fail_calls, threshold) and state.cooldown_ok((OVERRIDE_RATE, op), end, cfg):
            raise_(OVERRIDE_RATE, op, overridden, fail_calls)

    # unsure and gate-failure rates: above max(floor, k x baseline)
    for alert_type, hit, floor in ((UNSURE_RATE, is_ai_unsure, cfg.unsure_rate_floor),
                                   (GATE_FAILURE_RATE, has_gate_failure, cfg.gate_failure_rate_floor)):
        rate_rule(alert_type, hit, _max(_ratio(floor), _times(cfg.k, _baseline(window.prior, hit, cfg))))
    return out


def replay(records: list[Record], cfg: AlertConfig) -> list[RaisedAlert]:
    """Evaluate after every scan, in chain order, as if live. Deterministic."""
    state, out = AlertState(), []
    for end in range(len(records)):
        start = max(0, end - cfg.window_scans + 1)
        out += evaluate(Window(records[start:end + 1], start, records[:start]), cfg, state)
    return out


# ---- text -----------------------------------------------------------------------------------

def detail(alert_type: str, operator_id: str | None, value: str, start: int, end: int) -> str:
    """One plain sentence. Operator ids only: no names, no override reasons."""
    p, scans = pct(Decimal(value)), f"scans {start}-{end}"
    if alert_type == DEFECT_RATE:
        return f"Final FAIL rate was {p} over {scans}."
    if alert_type == OVERRIDE_RATE:
        return f"{operator_id} changed {p} of their AI FAIL calls to PASS over {scans}."
    if alert_type == UNSURE_RATE:
        return f"AI UNSURE rate was {p} over {scans}."
    if alert_type == GATE_FAILURE_RATE:
        return f"Capture check failure rate was {p} over {scans}."
    return f"{alert_type} was {p} over {scans}."


# ---- storage --------------------------------------------------------------------------------

class AlertOut(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    alert_type: str
    operator_id: str | None
    window_start_seq: int
    window_end_seq: int
    value: SixDec
    detail: str
    created_at: str


def _out(row: Alert) -> AlertOut:
    return AlertOut(alert_type=row.alert_type, operator_id=row.operator_id,
                    window_start_seq=row.window_start_seq, window_end_seq=row.window_end_seq,
                    value=row.value, created_at=row.created_at,
                    detail=detail(row.alert_type, row.operator_id, row.value,
                                  row.window_start_seq, row.window_end_seq))


def _stored(batch_id: str, unit_id: str) -> list[Alert]:
    with SessionLocal() as s:
        return list(s.scalars(select(Alert).where(Alert.batch_id == batch_id, Alert.unit_id == unit_id)
                              .order_by(Alert.window_end_seq, Alert.alert_type, Alert.operator_id)))


def alerts_for(batch_id: str) -> list[AlertOut]:
    """Evaluate the batch, store alerts not stored yet, return every stored alert.
    The caller has checked access (api/alerts.py). Writes only when there is a new alert."""
    with SessionLocal() as s:
        batch = s.get(Batch, batch_id)
        unit_id, limits_json = batch.unit_id, batch.buyer_limits_json
        records = records_for_batch(batch_id, s)
    limit = BuyerLimits.model_validate_json(limits_json).max_defect_rate if limits_json else None
    raised = replay(records, config(limit))
    known = {a.dedupe_key for a in _stored(batch_id, unit_id)}
    new = [a for a in raised if a.dedupe_key not in known]
    if new:
        with WriteSession.begin() as s:
            for a in new:
                try:
                    with s.begin_nested():  # a concurrent request stored it first: fine
                        s.add(Alert(unit_id=unit_id, batch_id=batch_id, alert_type=a.alert_type,
                                    operator_id=a.operator_id, window_start_seq=a.window_start_seq,
                                    window_end_seq=a.window_end_seq, value=a.value,
                                    dedupe_key=a.dedupe_key, created_at=a.created_at))
                except IntegrityError:
                    pass
    return [_out(r) for r in _stored(batch_id, unit_id)]
