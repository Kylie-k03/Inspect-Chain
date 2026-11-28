"""AQL-style block from a buyer-supplied sampling plan. Owner: P2. P2 Task 7 (stretch).

The plan lives in <DATA_DIR>/aql_plan.json (see docs/aql_plan.md for the format). Its numbers
come from the buyer's own plan or a LICENSED copy of ISO 2859-1 / ANSI Z1.4, and `source`
says which. Nothing here contains or guesses table values:
  * no file                          -> status "not_configured"
  * a file that does not validate     -> status "invalid_plan" (never a crash)
  * lot size outside every row        -> status "lot_not_covered"
When every item was scanned, the result is marked full_inspection: an optional comparison,
not a sampling result. It is a summary in a familiar format, not a certification.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ...config import get_settings
from ...schemas.dispatch import AqlClassResult, AqlOut, AqlPlan


def plan_path() -> Path:
    return get_settings().DATA_DIR / "aql_plan.json"


def load_plan(path: Path | None = None) -> tuple[AqlPlan | None, str | None]:
    """(plan, None) or (None, why not)."""
    path = path or plan_path()
    if not path.exists():
        return None, "not_configured"
    try:
        return AqlPlan.model_validate(json.loads(path.read_text(encoding="utf-8"))), None
    except (ValueError, ValidationError) as exc:
        return None, f"invalid_plan: {str(exc).splitlines()[0]}"


def aql_result(lot_size: int, records: list[dict[str, Any]], path: Path | None = None) -> AqlOut:
    plan, problem = load_plan(path)
    if plan is None:
        if problem == "not_configured":
            return AqlOut(status="not_configured",
                          message="AQL plan not configured: the buyer's plan has not been entered")
        return AqlOut(status="invalid_plan", message=f"AQL plan file could not be used ({problem})")

    row = next((r for r in plan.rows if r.lot_min <= lot_size <= r.lot_max), None)
    if row is None:
        return AqlOut(status="lot_not_covered", source=plan.source,
                      inspection_level=plan.inspection_level, lot_size=lot_size,
                      message=f"the buyer's plan has no row for a lot of {lot_size} items")

    fails = [r for r in records if r["final_verdict"] == "fail"]
    by_class = Counter(plan.defect_classes.get(r.get("defect_type") or "") for r in fails)
    unclassified = by_class.pop(None, 0)
    classes = [
        AqlClassResult(defect_class=cls, aql=lim.aql, accept=lim.accept, reject=lim.reject,
                       found=by_class.get(cls, 0), meets=by_class.get(cls, 0) <= lim.accept)
        for cls, lim in sorted(row.classes.items())
    ]
    full = len(records) >= lot_size
    note = (f"all {len(records)} of {lot_size} items inspected: shown as an optional comparison"
            if full else f"{len(records)} of {lot_size} items inspected against a sample of "
                         f"{row.sample_size}")
    if unclassified:
        note += f"; {unclassified} FAIL item(s) have a defect type the plan does not classify"
    return AqlOut(status="ok", message=note, source=plan.source,
                  inspection_level=plan.inspection_level, lot_size=lot_size,
                  sample_size=row.sample_size, full_inspection=full, classes=classes,
                  unclassified_found=unclassified,
                  # cannot claim the plan is met while some FAIL items have no class
                  meets=None if unclassified else all(c.meets for c in classes))
