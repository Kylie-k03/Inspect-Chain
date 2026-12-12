"""Batch Review Agent: plan, run, report. Owner: P3. P3 Task 5.

review(batch_id) -> BatchReview          contract 3.3, through agents.review (USE_STUBS_AGENTS)

  1. facts = batch_summary, computed by code (with the rest of the rule tools, all local)
  2. call 1 (Lyzr, task "plan"): facts + the allowed tools -> up to 4 steps
  3. code runs at most 4 steps with the read-only tools, on the SESSION batch only; an unknown
     tool or invalid arguments skips the step (logged)
  4. call 2 (Lyzr, task "report"): facts + tool outputs -> summary, findings, recommendation.
     Override reasons (operator text) travel only as DATA blocks (lyzr_client)
  5. every number and identifier in every text field must come from the facts and tool outputs
     (number guard), and no banned word may appear; otherwise template_review() is used
  6. rule findings the agent missed are merged into its findings (marked "Rule check: "), so
     the seeded high-override operator and the duplicates are reported every time
  7. the dispatch decision computed in code is what is shown; the agent's own recommendation
     is kept beside it (agent_recommendation)
  8. every call, argument and output is written to review_traces; Lyzr and cached results are
     also stored there as a "result" row and reused while the batch status and records are
     unchanged (cache key: status, chain tip, record count, prompt version). Template results
     are not reused, so the next request tries Lyzr again.

Budget: one lyzr_run per review: plan and report calls with one retry each (4 calls at most).
Open batches are refused (BAD_TRANSITION): the review needs final counts.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from ..config import get_settings
from ..core.errors import DomainError
from ..db.models_buyer import ReviewTrace
from ..db.models_core import Batch
from ..db.session import SessionLocal, WriteSession
from ..schemas.batch_review import BatchReview, ReviewFinding
from ..schemas.common import utc_now_ms
from ..schemas.rule_set import DispatchDecision
from ..services.trust.canonical import canonical_sha256
from .lyzr_client import call_lyzr, lyzr_run
from .number_guard import ungrounded
from .template_review import rule_findings, run_rule_tools, template_review
from .tools import TOOLS, call_tool, override_reasons, tool_list
from .tools.review_tools import lot_card_unused

log = logging.getLogger("inspect_chain.review")

MAX_STEPS = 4
AGENT = "review"
PROMPT_FILE = Path(__file__).resolve().parent / "prompts" / "batch_review.md"
BANNED_FILE = PROMPT_FILE.with_name("banned_words.txt")  # data, not a user-facing string


def _banned() -> re.Pattern[str]:
    words = [w.strip() for w in BANNED_FILE.read_text(encoding="utf-8").splitlines()
             if w.strip() and not w.startswith("#")]
    return re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b", re.I)


BANNED = _banned()
_BATCH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _prompt_sections() -> dict[str, str]:
    text = PROMPT_FILE.read_text(encoding="utf-8")
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    return {parts[i].strip(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


PROMPTS = _prompt_sections()
PROMPT_VERSION = hashlib.sha256(PROMPT_FILE.read_bytes()).hexdigest()[:16]


# ---- what Lyzr returns ---------------------------------------------------------------------
# Lyzr's Structured Output panel is strict: every property is required and no other property
# is allowed, so BOTH calls return all four fields in one flat shape:
#   {"steps": [{"tool", "serial_id", "limit", "why"}], "summary", "findings": [{"code",
#    "detail", "tool"}], "recommendation"}
# The plan call fills "steps" (summary "", findings [], recommendation ""); the report call
# fills the rest (steps []). Leftovers in the unused part are accepted and ignored.

_WIRE = ConfigDict(extra="forbid", strict=True)
_CODE = r"^[A-Z][A-Z0-9_]{0,63}$"


class WireStep(BaseModel):
    model_config = _WIRE
    tool: str  # checked against TOOLS by the loop: an unknown tool skips the step, not the plan
    serial_id: str  # "" when unused
    limit: str  # "" when unused
    why: str


class WireFinding(BaseModel):
    model_config = _WIRE
    code: str = Field(pattern=_CODE)
    detail: str
    tool: str  # "" when no tool applies


class PlanStep(BaseModel):
    """Internal form of a step: the tool and its arguments (only the non-empty ones)."""
    tool: str
    args: dict[str, str]
    why: str


class PlanReply(BaseModel):
    model_config = _WIRE
    steps: list[WireStep] = Field(min_length=1)  # a plan with no step is no plan: template
    summary: str  # leftover, ignored
    findings: list[WireFinding]  # leftover, ignored
    recommendation: Literal["", "ready", "hold", "re_inspect"]  # leftover, ignored

    def plan_steps(self) -> list[PlanStep]:
        return [PlanStep(tool=s.tool, why=s.why,
                         args={k: v for k, v in (("serial_id", s.serial_id), ("limit", s.limit)) if v})
                for s in self.steps]


class ReportReply(BaseModel):
    model_config = _WIRE
    steps: list[WireStep]  # leftover, ignored
    summary: str = Field(min_length=1, pattern=r"\S")  # must say something
    findings: list[WireFinding]
    recommendation: DispatchDecision  # "" is refused: template

    def review_findings(self) -> list[ReviewFinding]:
        return [ReviewFinding(code=f.code, detail=f.detail, tool=f.tool or None) for f in self.findings]


def plan_payload(facts: dict[str, Any]) -> dict[str, Any]:
    return {"task": "plan", "task_instructions": PROMPTS["Plan task"], "facts": facts,
            "allowed_tools": tool_list(), "max_steps": MAX_STEPS}


def report_payload(facts: dict[str, Any], tool_outputs: list[dict[str, Any]]) -> dict[str, Any]:
    return {"task": "report", "task_instructions": PROMPTS["Report task"], "facts": facts,
            "tool_outputs": tool_outputs}


# ---- traces -----------------------------------------------------------------------------

def _dump(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


class _Trace:
    """Collects one run's steps; written in one transaction at the end of the run."""

    def __init__(self, batch_id: str, unit_id: str):
        self.batch_id, self.unit_id = batch_id, unit_id
        self.run_id = uuid.uuid4().hex
        self.rows: list[dict[str, Any]] = []

    def add(self, kind: str, tool: str | None = None, args: Any = None, output: Any = None) -> None:
        self.rows.append({"kind": kind, "tool": tool, "args_json": _dump(args),
                          "output_json": _dump(output)})

    def write(self) -> None:
        now = utc_now_ms()
        with WriteSession.begin() as s:
            for step, row in enumerate(self.rows):
                s.add(ReviewTrace(unit_id=self.unit_id, batch_id=self.batch_id, run_id=self.run_id,
                                  step=step, credits_used=None, created_at=now, **row))


def _cache_args(key: str) -> str:
    return _dump({"cache_key": key})


def _cached(batch_id: str, key: str) -> BatchReview | None:
    with SessionLocal() as s:
        row = s.scalars(select(ReviewTrace).where(
            ReviewTrace.batch_id == batch_id, ReviewTrace.kind == "result",
            ReviewTrace.args_json == _cache_args(key)).order_by(ReviewTrace.id.desc())).first()
        return BatchReview.model_validate_json(row.output_json) if row else None


# ---- the loop ---------------------------------------------------------------------------

def _run_steps(plan: PlanReply, batch_id: str, trace: _Trace) -> list[dict[str, Any]]:
    if len(plan.steps) > MAX_STEPS:
        trace.add("plan_truncated", output={"steps_requested": len(plan.steps), "run": MAX_STEPS})
    outputs = []
    for step in plan.plan_steps()[:MAX_STEPS]:  # hard cap
        args = {k: v for k, v in step.args.items() if k != "batch_id"}  # session batch only
        if step.tool not in TOOLS:
            trace.add("skipped", step.tool, step.args, {"reason": "unknown tool"})
            log.warning("review %s: unknown tool %r skipped", batch_id, step.tool)
            continue
        try:
            out = call_tool(step.tool, args, batch_id)
        except ValidationError as exc:
            trace.add("skipped", step.tool, step.args,
                      {"reason": "invalid args", "errors": exc.error_count()})
            log.warning("review %s: invalid args for %s skipped", batch_id, step.tool)
            continue
        except DomainError as exc:
            trace.add("skipped", step.tool, step.args, {"reason": exc.code.value})
            continue
        trace.add("tool", step.tool, args, out)
        outputs.append({"tool": step.tool, "args": args, "output": out.model_dump(mode="json")})
    return outputs


def _notes(batch_id: str, tool_outputs: list[dict[str, Any]]) -> dict[str, str] | None:
    """Override reasons of the scans the agent looked at: operator text, sent as DATA only."""
    serials = [o["output"]["serial_id"] for o in tool_outputs
               if o["tool"] == "get_scan" and o["output"]["found"]
               and o["output"]["scan"]["has_override_reason"]]
    reasons = override_reasons(batch_id, serials) if serials else {}
    if not reasons:
        return None
    return {"override_reasons": "\n".join(f"{s}: {r}" for s, r in sorted(reasons.items()))}


def _rejected(report: ReportReply, grounding: dict[str, Any]) -> dict[str, Any] | None:
    """Why the agent's text cannot be shown (None: it can)."""
    texts = [report.summary] + [f.detail for f in report.findings]
    try:
        bad = [tok for t in texts for tok in ungrounded(t, grounding)]
    except Exception as exc:  # never trust text the guard could not check
        bad = [f"guard error: {type(exc).__name__}"]
    banned = sorted({m.group(0).lower() for t in texts for m in BANNED.finditer(t)})
    if bad or banned:
        return {"ungrounded": bad[:20], "banned": banned}
    return None


def _batch_state(batch_id: str) -> tuple[str, str, str | None, int, str]:
    if not isinstance(batch_id, str) or not _BATCH_ID.match(batch_id):
        raise DomainError("BAD_SHAPE", "batch_id must be 1-64 letters, digits, '-' or '_'")
    with SessionLocal() as s:
        b = s.get(Batch, batch_id)
        if b is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} not found")
        if b.status == "open":
            raise DomainError("BAD_TRANSITION", f"batch {batch_id} is open: the review needs a "
                              "completed batch", {"status": b.status})
        return b.unit_id, b.status, b.chain_tip, b.record_count, b.product_id


def cache_key(batch_id: str, status: str, chain_tip: str | None, record_count: int) -> str:
    return canonical_sha256({"batch_id": batch_id, "status": status, "chain_tip": chain_tip or "",
                             "record_count": record_count, "prompt": PROMPT_VERSION})


def review(batch_id: str) -> BatchReview:
    unit_id, status, tip, count, product_id = _batch_state(batch_id)
    key = cache_key(batch_id, status, tip, count)
    if lot_card_unused(product_id):
        key = canonical_sha256({"review": key, "lot_card": "not used for this product"})
    cached = _cached(batch_id, key)
    if cached is not None:
        return cached  # same status and records: no Lyzr call

    trace = _Trace(batch_id, unit_id)
    rule_outputs = run_rule_tools(batch_id)  # local and read-only; includes batch_summary
    facts = rule_outputs["batch_summary"]
    trace.add("facts", "batch_summary", {}, facts)

    report: ReportReply | None = None
    tool_outputs: list[dict[str, Any]] = []
    with lyzr_run(AGENT):
        payload = plan_payload(facts)
        plan = call_lyzr(AGENT, payload, PlanReply)
        trace.add("plan_call", None, payload, plan)
        if plan is not None:
            tool_outputs = _run_steps(plan, batch_id, trace)
            payload, notes = report_payload(facts, tool_outputs), _notes(batch_id, tool_outputs)
            report = call_lyzr(AGENT, payload, ReportReply, data_text=notes)
            trace.add("report_call", None, {**payload, "data_text": notes}, report)

    rules = rule_findings(rule_outputs)
    trace.add("rule_check", None, None, [f.model_dump(mode="json") for f in rules])

    if report is not None:
        why = _rejected(report, {"facts": facts, "tool_outputs": tool_outputs,
                                 "rule_outputs": rule_outputs})
        if why:
            trace.add("guard_rejected", None, None, why)
            log.warning("review %s: agent text rejected: %s", batch_id, why)
            report = None

    if report is None:
        result = template_review(batch_id, rule_outputs)
        trace.add("fallback", None, None, {"source": "template"})
        trace.add("result", None, None, result)
    else:
        agent_findings = report.review_findings()
        agent_codes = {f.code for f in agent_findings}
        merged = agent_findings + [f for f in rules if f.code not in agent_codes]
        decision = facts["dispatch"]["decision"]
        result = BatchReview(
            batch_id=batch_id, source="cached" if get_settings().DEMO_MODE else "lyzr",
            summary=report.summary, findings=merged, agent_recommendation=report.recommendation,
            dispatch_decision=decision, recommendation=decision)
        trace.add("result", None, {"cache_key": key}, result)
    trace.write()
    return result


# ---- reading the traces (api/review.py) --------------------------------------------------

class TraceStep(BaseModel):
    run_id: str
    step: int
    kind: str
    tool: str | None
    args: Any
    output: Any
    credits_used: int | None
    created_at: str


def latest_traces(batch_id: str, unit_id: str) -> list[TraceStep]:
    """Every step of the latest review run of the batch, in order; [] if it was never reviewed.
    The caller has checked access; unit_id keeps the query inside the caller's unit."""
    with SessionLocal() as s:
        last = s.scalars(select(ReviewTrace).where(ReviewTrace.batch_id == batch_id,
                                                   ReviewTrace.unit_id == unit_id)
                         .order_by(ReviewTrace.id.desc())).first()
        if last is None:
            return []
        rows = s.scalars(select(ReviewTrace).where(ReviewTrace.run_id == last.run_id,
                                                   ReviewTrace.unit_id == unit_id)
                         .order_by(ReviewTrace.step)).all()
        return [TraceStep(run_id=r.run_id, step=r.step, kind=r.kind, tool=r.tool,
                          args=json.loads(r.args_json) if r.args_json else None,
                          output=json.loads(r.output_json) if r.output_json else None,
                          credits_used=r.credits_used, created_at=r.created_at) for r in rows]
