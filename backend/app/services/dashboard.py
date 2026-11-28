"""Owner dashboard: one call with everything the batch screen shows. Owner: P2. P2 Task 10.

Counts come from the stored records (final verdicts) through the same stats_from_records() the
dispatch decision and the seeded manifests use, so the dashboard cannot disagree with them.
It degrades instead of failing when a teammate's part is not available yet.
"""

from __future__ import annotations

from collections import defaultdict

from ..core.errors import DomainError
from ..core.rbac import Principal, get_or_404
from ..db.models_core import Batch
from ..db.session import SessionLocal
from ..schemas.common import utc_now_ms
from ..schemas.dashboard import DashboardOut, OperatorStats, SecondOpinion
from .batches import batch_out
from .rules import dispatch as dispatch_svc
from .rules.dispatch import stats_from_records
from .trust.append import records_for_batch
from .trust.bundle_verify import ratio6


def _rate(num: int, den: int) -> str | None:
    return ratio6(num, den) if den else None


def for_batch(who: Principal, batch_id: str) -> DashboardOut:
    with SessionLocal() as s:
        batch = get_or_404(s, Batch, batch_id, who)
        records = records_for_batch(batch_id, s)
    notes: list[str] = []

    try:
        dispatch = dispatch_svc.for_batch(who, batch_id)
        figures = dispatch.figures
    except DomainError as exc:
        if exc.code.value != "NOT_IMPLEMENTED":
            raise
        dispatch = None
        _, figures = stats_from_records(records, batch.size)
        notes.append("Dispatch decision unavailable: pending scans cannot be read yet "
                     f"({exc.message}).")

    decided = [r for r in records if r["ai_verdict"] in ("pass", "fail")]
    overridden = [r for r in decided if r.get("human_override")
                  and r["human_override"]["decision"] != r["ai_verdict"]]

    per_op: dict[str, dict[str, int]] = defaultdict(lambda: {"scans": 0, "fails": 0, "over": 0})
    for r in records:
        op = per_op[r["operator_id"]]
        op["scans"] += 1
        if r["ai_verdict"] == "fail":
            op["fails"] += 1
            if r.get("human_override") and r["human_override"]["decision"] == "pass":
                op["over"] += 1
    operators = [OperatorStats(operator_id=k, scans=v["scans"], ai_fail_calls=v["fails"],
                               fail_overridden_to_pass=v["over"],
                               fail_override_rate=_rate(v["over"], v["fails"]))
                 for k, v in sorted(per_op.items())]

    compared = [r for r in records if r.get("second_opinion") in ("pass", "fail")]
    second = SecondOpinion(
        compared=len(compared),
        ai_failed_operator_passed=sum(r["second_opinion"] == "pass" and r["ai_verdict"] == "fail"
                                      for r in compared),
        disagreements=sum(r["second_opinion"] != r["ai_verdict"] for r in compared
                          if r["ai_verdict"] != "unsure"),
    )
    notes.append("Gate failures (rejected frames) appear once the scan route reports them.")
    if batch.seeded:
        notes.insert(0, "SEEDED demo batch: not real inspections.")

    return DashboardOut(
        batch=batch_out(batch, who), figures=figures,
        yield_rate=_rate(figures.final_pass, figures.scanned),
        unsure_count=sum(r["ai_verdict"] == "unsure" for r in records),
        override_count=len(overridden), override_rate=_rate(len(overridden), len(decided)),
        operators=operators, second_opinion=second, gate_failures=None, dispatch=dispatch,
        notes=notes, generated_at=utc_now_ms(),
    )
