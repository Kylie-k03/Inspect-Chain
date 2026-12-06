"""Fixed rule script and template fallback of the Batch Review Agent. Owner: P3. P3 Task 5.

rule_findings(outputs) is the fixed rule script (spec Task 5 step 5): plain thresholds over the
read-only tools' outputs, no model involved. It is used three ways:
  * template_review() writes the whole review from it when Lyzr is off or fails;
  * batch_review merges any rule finding the agent missed into the agent's output, so the
    seeded high-override operator and the duplicates are reported every time;
  * tests compare it with issues planted in test batches.
Every rule finding's detail starts with RULE_PREFIX so it can be told apart from the agent's.
All numbers in the text come from the tool outputs, so the number guard passes.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..schemas.batch_review import BatchReview, ReviewFinding
from ..services.rules.dispatch import pct
from .lyzr_client import register_template
from .tools import call_tool

RULE_PREFIX = "Rule check: "

# Thresholds of the rule script (decisions of 2026-12-03)
HIGH_OVERRIDE_RATE = Decimal("0.300000")  # share of an operator's AI FAIL calls changed to PASS
MIN_AI_FAIL_CALLS = 5  # per-operator minimum before an override rate is judged
MIN_LOW_LIGHTING_SCANS = 5  # low-lighting scans (below the LOW_LIGHTING heuristic) before a finding
MIN_SECOND_OPINION_DISAGREEMENTS = 2  # items an operator passed that the AI failed

RULE_TOOLS = ("batch_summary", "override_stats", "find_duplicates", "lighting_and_capture_stats",
              "second_opinion_stats")
DECISION_WORDS = {"ready": "READY TO DISPATCH", "hold": "HOLD", "re_inspect": "RE-INSPECT"}


def run_rule_tools(batch_id: str) -> dict[str, dict[str, Any]]:
    """The tool outputs the rule script needs, as JSON-ready dicts (all local, read-only)."""
    return {name: call_tool(name, {}, batch_id).model_dump(mode="json") for name in RULE_TOOLS}


def _finding(code: str, tool: str, detail: str) -> ReviewFinding:
    return ReviewFinding(code=code, detail=RULE_PREFIX + detail, tool=tool)


def _pct(six_dec: str) -> str:
    return pct(Decimal(six_dec))


def rule_findings(outputs: dict[str, dict[str, Any]]) -> list[ReviewFinding]:
    """The fixed rule script. Same outputs in, same findings out, in a fixed order."""
    found: list[ReviewFinding] = []

    for op in outputs["override_stats"]["operators"]:
        rate = op["fail_override_rate"]
        if rate is not None and op["ai_fail_calls"] >= MIN_AI_FAIL_CALLS \
                and Decimal(rate) >= HIGH_OVERRIDE_RATE:
            found.append(_finding(
                "HIGH_OVERRIDE_RATE", "override_stats",
                f"{op['operator_id']} changed {op['overridden_fail_calls']} of "
                f"{op['ai_fail_calls']} AI FAIL calls to PASS ({_pct(rate)})."))

    dups = outputs["find_duplicates"]
    if dups["duplicate_scans"] > 0:
        pairs = "; ".join(" = ".join(g["serial_ids"]) for g in dups["groups"])
        found.append(_finding(
            "DUPLICATE_IMAGES", "find_duplicates",
            f"{dups['duplicate_scans']} scan(s) reuse a photo already scanned in this batch "
            f"({pairs})."))

    light = outputs["lighting_and_capture_stats"]
    if light["low_lighting_scans"] >= MIN_LOW_LIGHTING_SCANS:
        serials = light["low_lighting_serials"]
        found.append(_finding(
            "LOW_LIGHTING", "lighting_and_capture_stats",
            f"{light['low_lighting_scans']} scan(s) have a lighting score below "
            f"{light['low_lighting_threshold']} ({light['low_lighting_note']}), from "
            f"{serials[0]} to {serials[-1]}."))

    if light["lot_card_mismatch"] or light["lot_card_unreadable"]:
        parts = []
        if light["lot_card_mismatch"]:
            parts.append(f"{light['lot_card_mismatch']} scan(s) show a different lot card")
        if light["lot_card_unreadable"]:
            parts.append(f"{light['lot_card_unreadable']} lot card(s) could not be read")
        found.append(_finding("LOT_CARD_PROBLEMS", "lighting_and_capture_stats",
                              " and ".join(parts) + "."))

    second = outputs["second_opinion_stats"]
    for op in second["operators"]:
        if op["operator_pass_ai_fail"] >= MIN_SECOND_OPINION_DISAGREEMENTS:
            found.append(_finding(
                "SECOND_OPINION_DISAGREEMENT", "second_opinion_stats",
                f"{op['operator_id']} passed {op['operator_pass_ai_fail']} item(s) that the AI "
                "failed, in second-opinion mode."))
    return found


def template_summary(summary: dict[str, Any], findings: list[ReviewFinding]) -> str:
    """Plain-text summary from batch_summary alone; every number is a fact."""
    d = summary["dispatch"]
    text = (f"Batch {summary['batch_id']}: {summary['scanned']} of {summary['batch_size']} items "
            f"inspected, {summary['final_fail']} failed (defect rate {_pct(summary['defect_rate'])}). "
            f"Dispatch decision: {DECISION_WORDS[d['decision']]}")
    text += f" ({'; '.join(d['reasons'])})." if d["reasons"] else "."
    text += (f" The rule check raised {len(findings)} finding(s)." if findings
             else " The rule check raised no findings.")
    if summary["seeded"]:
        text += " Seeded demo data, not real inspections."
    return text


def template_review(batch_id: str, outputs: dict[str, dict[str, Any]] | None = None) -> BatchReview:
    """The whole review from the rule script, with no model. Source "template"."""
    outputs = outputs or run_rule_tools(batch_id)
    summary = outputs["batch_summary"]
    findings = rule_findings(outputs)
    decision = summary["dispatch"]["decision"]
    return BatchReview(batch_id=batch_id, source="template",
                       summary=template_summary(summary, findings), findings=findings,
                       agent_recommendation=None, dispatch_decision=decision,
                       recommendation=decision)


@register_template("review")
def _review_template(facts: dict[str, Any]) -> BatchReview:
    """lyzr_client's template registry hook: facts = {"batch_id", "outputs"?}."""
    return template_review(facts["batch_id"], facts.get("outputs"))
