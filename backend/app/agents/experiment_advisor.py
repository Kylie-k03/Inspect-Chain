"""Experiment advisor: which detector configuration to use, from P1's evaluation reports.
Owner: P3 (Task 6).

candidates(reports) -> list[Candidate]      one per eval_report.json (scripts/eval.py output)
choose(cands) -> Choice                       CODE picks the configuration; no LLM involved
advise(reports) -> AdviceOut                  the choice, plus an explanation from Lyzr ("advisor")
                                              or the template, checked by the number guard

The choice, in order (escapes are the costly error, so they come first):
  1. lowest escape rate (defective items called PASS)
  2. then lowest false-reject rate (good items called FAIL)
  3. then lowest share sent to a person (UNSURE)
  4. then lowest median scan time; then the configuration label, so the result is stable
Rates are compared as six-decimal strings converted to Decimal; P1's JSON floats are rounded to
six decimals once, here, and never sent anywhere as floats. A report from synthetic photos or
from a repeated run of the same test split is still compared, but the advice says so: it is not
an accuracy result. Lyzr only explains; it never picks, and every number it writes must be in
the facts (number guard), otherwise the template text is used.
"""

from __future__ import annotations

import statistics
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..services.rules.dispatch import pct
from .lyzr_client import lyzr_run, register_template, run_with_fallback

AGENT = "advisor"


class Candidate(BaseModel):
    config: str  # the report's folder or a label given by the caller
    backbone: str
    model_version: str
    escape_rate: str  # six decimals, fraction
    false_reject_rate: str
    review_rate: str
    median_ms: int | None
    test_items: int
    synthetic: bool
    run: int  # 1 = first run on this test split (the one to report)


class Choice(BaseModel):
    chosen: str
    order: list[str]  # every config, best first
    deciding_measure: str  # which measure separated the chosen config from the runner-up


class AdviceReply(BaseModel):
    summary: str = Field(max_length=1500)
    tradeoffs: str = Field(max_length=1500)


class AdviceOut(BaseModel):
    choice: Choice
    candidates: list[Candidate]
    explanation: AdviceReply
    source: Literal["lyzr", "cached", "template"]
    warnings: list[str]


def _six(v: Any) -> str:
    return f"{Decimal(str(v)).quantize(Decimal('0.000001')):f}"


def candidates(reports: list[tuple[str, dict[str, Any]]]) -> list[Candidate]:
    out = []
    for label, r in reports:
        s, meta = r["summary"], r["meta"]
        ms = [i["ms"] for i in r.get("items", []) if i.get("ms") is not None]
        out.append(Candidate(
            config=label, backbone=str(meta.get("backbone", "unknown")),
            model_version=str(meta["thresholds"]["model_version"]),
            escape_rate=_six(s["escape_rate"]), false_reject_rate=_six(s["false_reject_rate"]),
            review_rate=_six(s["review_rate"]), median_ms=int(round(statistics.median(ms))) if ms else None,
            test_items=len(r.get("items", [])), synthetic=bool(meta.get("synthetic")), run=int(r.get("run", 1))))
    return out


MEASURES = ("escape_rate", "false_reject_rate", "review_rate", "median_ms")


def _key(c: Candidate) -> tuple:
    big = 10 ** 9
    return (Decimal(c.escape_rate), Decimal(c.false_reject_rate), Decimal(c.review_rate),
            c.median_ms if c.median_ms is not None else big, c.config)


def choose(cands: list[Candidate]) -> Choice:
    if not cands:
        raise ValueError("no evaluation reports to compare")
    ranked = sorted(cands, key=_key)
    deciding = "only one configuration"
    if len(ranked) > 1:
        a, b = _key(ranked[0]), _key(ranked[1])
        deciding = next((m for m, x, y in zip(MEASURES, a, b) if x != y), "configuration label")
    return Choice(chosen=ranked[0].config, order=[c.config for c in ranked], deciding_measure=deciding)


def _warnings(cands: list[Candidate]) -> list[str]:
    w = []
    for c in cands:
        if c.synthetic:
            w.append(f"{c.config}: synthetic photos, not an accuracy result")
        if c.run > 1:
            w.append(f"{c.config}: run {c.run} on the same test split; report run 1")
    return w


def _facts(cands: list[Candidate], choice: Choice) -> dict[str, Any]:
    return {"choice": choice.model_dump(), "candidates": [c.model_dump() for c in cands],
            "warnings": _warnings(cands)}


LABEL = {"escape_rate": "escape rate", "false_reject_rate": "false-reject rate",
         "review_rate": "share sent to a person", "median_ms": "median scan time"}


@register_template(AGENT)
def template_advice(facts: dict[str, Any]) -> AdviceReply:
    by = {c["config"]: c for c in facts["candidates"]}
    best = by[facts["choice"]["chosen"]]
    order = facts["choice"]["order"]
    measure = facts["choice"]["deciding_measure"]
    summary = (f"Use {best['config']} ({best['backbone']}, model {best['model_version']}): escapes "
               f"{pct(Decimal(best['escape_rate']))}, false rejects {pct(Decimal(best['false_reject_rate']))}, "
               f"sent to a person {pct(Decimal(best['review_rate']))}.")
    if len(order) > 1:
        runner = by[order[1]]
        tradeoffs = (f"It beats {runner['config']} on {LABEL.get(measure, measure)} (escapes "
                     f"{pct(Decimal(runner['escape_rate']))}, false rejects "
                     f"{pct(Decimal(runner['false_reject_rate']))}, sent to a person "
                     f"{pct(Decimal(runner['review_rate']))}). Escapes are compared first because a "
                     "defective item shipped as PASS costs the most.")
    else:
        tradeoffs = "Only one configuration was evaluated, so there is nothing to compare it with."
    if facts["warnings"]:
        tradeoffs += " Caution: " + "; ".join(facts["warnings"]) + "."
    return AdviceReply(summary=summary, tradeoffs=tradeoffs)


def advise(reports: list[tuple[str, dict[str, Any]]]) -> AdviceOut:
    cands = candidates(reports)
    choice = choose(cands)
    facts = _facts(cands, choice)
    with lyzr_run(AGENT):
        explanation, source = run_with_fallback(AGENT, facts, AdviceReply, facts)
    return AdviceOut(choice=choice, candidates=cands, explanation=explanation, source=source,
                     warnings=facts["warnings"])
