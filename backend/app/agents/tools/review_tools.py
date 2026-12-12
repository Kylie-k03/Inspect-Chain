"""Read-only tools of the Batch Review Agent. Owner: P3. P3 Task 5.

Each tool has a Pydantic Args model and Output model (strict, no floats: rates are six-decimal
strings, counts are ints) and reads one batch's records once through P2's records_for_batch().
Counting is never reimplemented: batch_summary is the report manifest (P2's stats_from_records,
dispatch_decision, ratio6) and overrides use the manifest's is_override().

The batch id is SESSION-BOUND: call_tool() always overwrites any batch_id in the agent's
arguments with the batch under review (spec Task 5, "Cases that break").

Outputs carry only computed facts: serial ids and operator ids (e.g. "op3"), never image
hashes or operator-written text. Override reasons are operator text: they are read separately
by override_reasons() and travel to Lyzr only inside DATA blocks.

Data that does not exist is reported as "not available", never estimated:
  * near-duplicate photos: P1's perceptual duplicate check has not shipped; only exact image
    hashes are compared;
  * second opinions: only when an operator worked in second-opinion mode.
LOW_LIGHTING is a review heuristic, not a P1 gate (request R-29 to P1).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from statistics import median_low
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ...core.errors import DomainError
from ...db.models_core import Batch
from ...db.session import SessionLocal
from ...schemas.common import SixDec, fmt6
from ...schemas.report_manifest import DispatchBlock, ManifestFlag
from ...services.capture import config as capture_config
from ...services.report.manifest_builder import build_manifest, is_override
from ...services.trust.append import records_for_batch
from ...services.trust.bundle_verify import ratio6

LOW_LIGHTING = "0.700000"  # review heuristic until P1 states the poor-lighting threshold (R-29)
LOW_LIGHTING_NOTE = ("review heuristic, not a capture gate: lighting_score below this value is "
                     "counted as low lighting")
NEAR_DUPLICATES = "not available: P1's near-duplicate photo check has not shipped"
NO_SECOND_OPINION = "not available: no operator used second-opinion mode in this batch"
_SERIAL = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"

_STRICT = ConfigDict(extra="forbid", strict=True)


# ---- args -----------------------------------------------------------------------------

class ToolArgs(BaseModel):
    model_config = _STRICT
    batch_id: str = Field(pattern=_SERIAL)  # always the session batch (call_tool overwrites it)


class ClosestCallsArgs(ToolArgs):
    limit: str = Field(default="5", pattern=r"^(10|[1-9])$")  # a string: Lyzr sends strings


class GetScanArgs(ToolArgs):
    serial_id: str = Field(pattern=_SERIAL)


# ---- outputs --------------------------------------------------------------------------

class _Out(BaseModel):
    model_config = _STRICT


class BatchSummaryOut(_Out):
    batch_id: str
    status: str
    seeded: bool
    batch_size: int
    scanned: int
    coverage: SixDec
    final_pass: int
    final_fail: int
    unsure_resolved: int
    overrides: int
    defect_rate: SixDec
    defect_mix: dict[str, int]
    flags: list[ManifestFlag]
    dispatch: DispatchBlock
    buyer_limits: dict[str, SixDec] | None  # the limits the dispatch reasons quote
    threshold_pass: SixDec | None
    threshold_unsure: SixDec | None
    model_version: str | None
    rule_set_version: str | None
    operators: list[str]


class CardlessCupSummary(BatchSummaryOut):
    lot_card: Literal["not used for this product"] = "not used for this product"


def lot_card_unused(product_id: str) -> bool:
    # Only the P-02 cup demo pairs gray-card-off capture with no lot card.
    return product_id == "P-02" and capture_config.load(product_id).config.gray_card == "off"


class OperatorOverrides(_Out):
    operator_id: str
    scans: int
    ai_pass_calls: int
    ai_fail_calls: int
    ai_unsure_calls: int
    overrides: int  # definite AI calls changed by a person (is_override)
    overridden_fail_calls: int  # AI FAIL calls a person changed to PASS
    fail_override_rate: SixDec | None  # overridden_fail_calls / ai_fail_calls; None if no AI FAIL
    override_rate: SixDec | None  # overrides / (ai_pass_calls + ai_fail_calls)


class OverrideStatsOut(_Out):
    operators: list[OperatorOverrides]
    total_overrides: int
    highest_fail_override_operator: str | None


class DuplicateGroup(_Out):
    serial_ids: list[str]
    operator_ids: list[str]


class DuplicatesOut(_Out):
    method: str
    duplicate_scans: int  # scans beyond the first with the same image (= manifest DUPLICATE_IMAGE)
    groups: list[DuplicateGroup]
    near_duplicates: str


class CameraCount(_Out):
    camera_id: str
    scans: int


class LightingCaptureOut(_Out):
    source: Literal["seeded", "recorded"]
    scans: int
    lighting_min: SixDec
    lighting_median: SixDec  # lower median
    lighting_max: SixDec
    low_lighting_threshold: SixDec
    low_lighting_note: str
    low_lighting_scans: int
    low_lighting_serials: list[str]
    longest_low_lighting_run: int  # consecutive serials below the threshold
    glare_masked_pct_median: SixDec  # lower median, % of the inspection region
    glare_masked_pct_max: SixDec
    gate_failures: dict[str, int]  # only gates that failed at least once
    cameras: list[CameraCount]
    lot_card_unreadable: int
    lot_card_mismatch: int


class CloseCall(_Out):
    serial_id: str
    operator_id: str
    detector_score: SixDec
    nearest_threshold: Literal["pass", "unsure"]
    distance: SixDec
    ai_verdict: str
    final_verdict: str


class ClosestCallsOut(_Out):
    calls: list[CloseCall]


class OperatorSecondOpinion(_Out):
    operator_id: str
    scans_with_second_opinion: int
    agree_with_ai: int  # same call as a definite AI verdict
    operator_pass_ai_fail: int
    operator_fail_ai_pass: int
    ai_unsure: int  # the AI said UNSURE: no agreement to measure


class SecondOpinionOut(_Out):
    available: bool
    note: str
    operators: list[OperatorSecondOpinion]


class ScanView(_Out):
    serial_id: str
    operator_id: str
    detector_score: SixDec
    threshold_pass: SixDec
    threshold_unsure: SixDec
    model_version: str
    ai_verdict: str
    final_verdict: str
    override_decision: str | None
    override_by: str | None
    has_override_reason: bool  # the reason itself is operator text: never in tool output
    second_opinion: str | None
    defect_type: str | None
    severity_pct: SixDec
    rule_id: str | None
    rule_result: str | None
    lighting_score: SixDec
    glare_masked_pct: SixDec
    gate_results: dict[str, str]
    lot_card_match: bool | None
    camera_id: str


class GetScanOut(_Out):
    serial_id: str
    found: bool  # False also for a serial of another batch: tools see only the session batch
    scan: ScanView | None


# ---- reading --------------------------------------------------------------------------

def _load(batch_id: str) -> tuple[Batch, list[dict[str, Any]]]:
    """The batch row and its records, sorted by serial id. One session, two reads."""
    with SessionLocal() as s:
        batch = s.get(Batch, batch_id)
        if batch is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} not found")
        records = sorted(records_for_batch(batch_id, s), key=lambda r: r["serial_id"])
        s.expunge(batch)
    return batch, records


# ---- tools ----------------------------------------------------------------------------

def batch_summary(args: ToolArgs) -> BatchSummaryOut:
    batch, recs = _load(args.batch_id)
    m = build_manifest(batch, recs)
    summary_type = BatchSummaryOut
    if lot_card_unused(batch.product_id):
        summary_type = CardlessCupSummary
        m["flags"] = [f for f in m["flags"] if f["code"] != "LOT_CARD_UNREADABLE"]
    return summary_type(
        batch_id=m["batch_id"], status=batch.status, seeded=m["seeded"], batch_size=m["batch_size"],
        scanned=m["scanned"], coverage=m["coverage"], final_pass=m["pass"], final_fail=m["fail"],
        unsure_resolved=m["unsure_resolved"], overrides=m["overrides"], defect_rate=m["defect_rate"],
        defect_mix=m["defect_mix"], flags=[ManifestFlag(**f) for f in m["flags"]],
        dispatch=DispatchBlock(**m["dispatch"]), buyer_limits=m.get("buyer_limits"),
        threshold_pass=m.get("threshold_pass"),
        threshold_unsure=m.get("threshold_unsure"), model_version=m.get("model_version"),
        rule_set_version=m.get("rule_set_version"),
        operators=sorted({r["operator_id"] for r in recs}))


def override_stats(args: ToolArgs) -> OverrideStatsOut:
    _, recs = _load(args.batch_id)
    by_op: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in recs:
        by_op[r["operator_id"]].append(r)
    ops = []
    for op in sorted(by_op):
        rs = by_op[op]
        ai = Counter(r["ai_verdict"] for r in rs)
        overrides = sum(is_override(r) for r in rs)
        fail_over = sum(is_override(r) and r["ai_verdict"] == "fail" for r in rs)
        definite = ai["pass"] + ai["fail"]
        ops.append(OperatorOverrides(
            operator_id=op, scans=len(rs), ai_pass_calls=ai["pass"], ai_fail_calls=ai["fail"],
            ai_unsure_calls=ai["unsure"], overrides=overrides, overridden_fail_calls=fail_over,
            fail_override_rate=ratio6(fail_over, ai["fail"]) if ai["fail"] else None,
            override_rate=ratio6(overrides, definite) if definite else None))
    # highest rate first; ties: more AI FAIL calls, then the lower operator id
    rated = sorted((o for o in ops if o.fail_override_rate and Decimal(o.fail_override_rate) > 0),
                   key=lambda o: (-Decimal(o.fail_override_rate), -o.ai_fail_calls, o.operator_id))
    return OverrideStatsOut(operators=ops, total_overrides=sum(o.overrides for o in ops),
                            highest_fail_override_operator=rated[0].operator_id if rated else None)


def find_duplicates(args: ToolArgs) -> DuplicatesOut:
    _, recs = _load(args.batch_id)
    by_image: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in recs:
        by_image[r["image_sha256_full"]].append(r)
    groups = sorted((DuplicateGroup(serial_ids=sorted(r["serial_id"] for r in rs),
                                    operator_ids=sorted({r["operator_id"] for r in rs}))
                     for rs in by_image.values() if len(rs) > 1), key=lambda g: g.serial_ids)
    return DuplicatesOut(method="exact image hash (same full-resolution photo bytes)",
                         duplicate_scans=sum(len(g.serial_ids) - 1 for g in groups),
                         groups=groups, near_duplicates=NEAR_DUPLICATES)


def lighting_and_capture_stats(args: ToolArgs) -> LightingCaptureOut:
    batch, recs = _load(args.batch_id)
    if not recs:
        raise DomainError("EMPTY_BATCH", f"batch {args.batch_id} has no records")
    low = Decimal(LOW_LIGHTING)
    light = [Decimal(r["lighting_score"]) for r in recs]
    glare = [Decimal(r["glare_masked_pct"]) for r in recs]
    low_serials = [r["serial_id"] for r in recs if Decimal(r["lighting_score"]) < low]
    run = longest = 0
    for r in recs:  # serial order
        run = run + 1 if Decimal(r["lighting_score"]) < low else 0
        longest = max(longest, run)
    gates = Counter(g for r in recs for g, v in r["gate_results"].items() if v == "fail")
    cams = Counter(r["camera_id"] for r in recs)
    return LightingCaptureOut(
        source="seeded" if batch.seeded else "recorded", scans=len(recs),
        lighting_min=fmt6(min(light)), lighting_median=fmt6(median_low(light)),
        lighting_max=fmt6(max(light)), low_lighting_threshold=LOW_LIGHTING,
        low_lighting_note=LOW_LIGHTING_NOTE, low_lighting_scans=len(low_serials),
        low_lighting_serials=low_serials, longest_low_lighting_run=longest,
        glare_masked_pct_median=fmt6(median_low(glare)), glare_masked_pct_max=fmt6(max(glare)),
        gate_failures=dict(sorted(gates.items())),
        cameras=[CameraCount(camera_id=c, scans=n) for c, n in sorted(cams.items())],
        lot_card_unreadable=0 if lot_card_unused(batch.product_id) else sum(r["lot_card_match"] is None for r in recs),
        lot_card_mismatch=sum(r["lot_card_match"] is False for r in recs))


def closest_calls(args: ClosestCallsArgs) -> ClosestCallsOut:
    _, recs = _load(args.batch_id)
    calls = []
    for r in recs:
        score = Decimal(r["detector_score"])
        d_pass = abs(score - Decimal(r["threshold_pass"]))
        d_unsure = abs(score - Decimal(r["threshold_unsure"]))
        nearest, dist = ("pass", d_pass) if d_pass <= d_unsure else ("unsure", d_unsure)
        calls.append((dist, r["serial_id"], CloseCall(
            serial_id=r["serial_id"], operator_id=r["operator_id"],
            detector_score=r["detector_score"], nearest_threshold=nearest, distance=fmt6(dist),
            ai_verdict=r["ai_verdict"], final_verdict=r["final_verdict"])))
    calls.sort(key=lambda c: (c[0], c[1]))
    return ClosestCallsOut(calls=[c[2] for c in calls[:int(args.limit)]])


def second_opinion_stats(args: ToolArgs) -> SecondOpinionOut:
    _, recs = _load(args.batch_id)
    by_op: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in recs:
        if r["second_opinion"] is not None:
            by_op[r["operator_id"]].append(r)
    if not by_op:
        return SecondOpinionOut(available=False, note=NO_SECOND_OPINION, operators=[])
    ops = [OperatorSecondOpinion(
        operator_id=op, scans_with_second_opinion=len(rs),
        agree_with_ai=sum(r["second_opinion"] == r["ai_verdict"] for r in rs),
        operator_pass_ai_fail=sum(r["second_opinion"] == "pass" and r["ai_verdict"] == "fail" for r in rs),
        operator_fail_ai_pass=sum(r["second_opinion"] == "fail" and r["ai_verdict"] == "pass" for r in rs),
        ai_unsure=sum(r["ai_verdict"] == "unsure" for r in rs)) for op, rs in sorted(by_op.items())]
    others = sorted({r["operator_id"] for r in recs} - set(by_op))
    note = "recorded for " + ", ".join(sorted(by_op))
    if others:
        note += "; not available for " + ", ".join(others) + " (second-opinion mode not used)"
    return SecondOpinionOut(available=True, note=note, operators=ops)


def get_scan(args: GetScanArgs) -> GetScanOut:
    _, recs = _load(args.batch_id)
    r = next((x for x in recs if x["serial_id"] == args.serial_id), None)
    if r is None:
        return GetScanOut(serial_id=args.serial_id, found=False, scan=None)
    o = r["human_override"]
    return GetScanOut(serial_id=args.serial_id, found=True, scan=ScanView(
        serial_id=r["serial_id"], operator_id=r["operator_id"], detector_score=r["detector_score"],
        threshold_pass=r["threshold_pass"], threshold_unsure=r["threshold_unsure"],
        model_version=r["model_version"], ai_verdict=r["ai_verdict"],
        final_verdict=r["final_verdict"], override_decision=o["decision"] if o else None,
        override_by=o["operator_id"] if o else None, has_override_reason=bool(o and o.get("reason")),
        second_opinion=r["second_opinion"], defect_type=r["defect_type"],
        severity_pct=r["severity_pct"], rule_id=r["rule_id"], rule_result=r["rule_result"],
        lighting_score=r["lighting_score"], glare_masked_pct=r["glare_masked_pct"],
        gate_results=dict(sorted(r["gate_results"].items())), lot_card_match=r["lot_card_match"],
        camera_id=r["camera_id"]))


def override_reasons(batch_id: str, serial_ids: list[str]) -> dict[str, str]:
    """Operator-written override reasons for these serials of the session batch. Operator text:
    send it to Lyzr only as data_text (DATA blocks), never in facts or instructions."""
    _, recs = _load(batch_id)
    wanted = set(serial_ids)
    return {r["serial_id"]: r["human_override"]["reason"] for r in recs
            if r["serial_id"] in wanted and r["human_override"] and r["human_override"].get("reason")}


# ---- registry -------------------------------------------------------------------------

@dataclass(frozen=True)
class Tool:
    name: str
    args: type[ToolArgs]
    output: type[BaseModel]
    run: Callable[[Any], BaseModel]
    returns: str  # one line for the agent's tool list


TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("batch_summary", ToolArgs, BatchSummaryOut, batch_summary,
         "counts, rates, defect mix, audit flags and the dispatch decision"),
    Tool("override_stats", ToolArgs, OverrideStatsOut, override_stats,
         "per operator: AI calls, overrides and override rates"),
    Tool("find_duplicates", ToolArgs, DuplicatesOut, find_duplicates,
         "scans that reuse the same photo, grouped by serial id"),
    Tool("lighting_and_capture_stats", ToolArgs, LightingCaptureOut, lighting_and_capture_stats,
         "lighting and glare figures, low-lighting scans, gate failures, cameras, lot cards"),
    Tool("closest_calls", ClosestCallsArgs, ClosestCallsOut, closest_calls,
         "scans whose detector score is nearest a threshold (args: limit '1'-'10')"),
    Tool("second_opinion_stats", ToolArgs, SecondOpinionOut, second_opinion_stats,
         "operator second opinions compared with the AI, where recorded"),
    Tool("get_scan", GetScanArgs, GetScanOut, get_scan,
         "one scan of this batch by serial id (args: serial_id)"),
)}

TOOL_ARGS = {"closest_calls": ["limit"], "get_scan": ["serial_id"]}


def tool_list() -> list[dict[str, Any]]:
    """The allowed tools as sent to the agent in the plan call (key "tool", like a plan step)."""
    return [{"tool": t.name, "args": TOOL_ARGS.get(t.name, []), "returns": t.returns}  # not "name": the guard refuses it
            for t in TOOLS.values()]


def call_tool(name: str, args: dict[str, Any] | None, batch_id: str) -> BaseModel:
    """Run one tool on the SESSION batch. Raises KeyError for an unknown tool and
    pydantic.ValidationError for invalid arguments; any batch_id in `args` is overwritten."""
    tool = TOOLS[name]
    validated = tool.args.model_validate({**(args or {}), "batch_id": batch_id})
    return tool.run(validated)
