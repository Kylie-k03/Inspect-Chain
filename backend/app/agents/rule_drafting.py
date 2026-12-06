"""Rule drafting agent: buyer specification text -> a DRAFT rule set. Owner: P3 (Task 6).

draft_rules(source_text) -> RuleDraftOut

Nothing is saved here. The owner reads the draft, fixes anything marked "owner must enter",
and saves it through POST /products/{id}/rule-sets, where every rule still needs the owner's
confirmation before it can be activated (R-10).

Who does what:
  * Lyzr (agent "rule_drafting") reads the buyer's text and proposes rules. The text goes in a
    DATA block (never instructions); the facts are only the allowed defect types and the units.
  * Without Lyzr (no key, DEMO_MODE miss, error, budget spent) a plain template parser does the
    same job for simple sentences ("stains over 2% rejected", "more than 3 scratches: review").
  * Code then checks EVERY proposal, whichever wrote it:
      - the defect type must be one the operator screen can record (ALLOWED_DEFECT_TYPES);
      - the rule's quote must be a sentence of the buyer's text, and every number (area %,
        count) must appear in that quote: any other number is dropped and the rule is marked
        "owner must enter";
      - an area is a percentage of the inspection region, above 0 and at most 100;
      - one rule per defect type (a later duplicate is marked);
      - a missing action is never guessed.
Only rules that pass every check are offered as `ready_rules`, in the exact shape of the
rule-set route (source "buyer").
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field

from ..schemas.common import SixDec
from ..schemas.rule_set import Rule
from .lyzr_client import lyzr_run, register_template, run_with_fallback

AGENT = "rule_drafting"
# The defect types an operator can tap (frontend/src/operator/Decision.tsx DEFECT_TYPES).
ALLOWED_DEFECT_TYPES = ("stain", "tear", "scratch", "crease")
MAX_RULES = 20
MAX_TEXT = 8000

SYNONYMS = {
    "stain": ("stain", "stains", "stained", "spot", "spots", "discolouration", "discoloration", "mark", "marks"),
    "tear": ("tear", "tears", "torn", "rip", "rips", "ripped"),
    "scratch": ("scratch", "scratches", "scratched", "scuff", "scuffs"),
    "crease": ("crease", "creases", "creased", "fold", "folds", "wrinkle", "wrinkles"),
}
_WORD_TO_TYPE = {w: t for t, words in SYNONYMS.items() for w in words}
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])")
_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent\b|per cent\b)")
_COUNT = re.compile(r"\b(?:more than|over|above|exceeding|at most|max(?:imum)?|up to|no more than)\s+"
                    r"(\d+)\b(?!\s*(?:%|percent|per cent|\.\d))")
_REJECT = re.compile(r"\b(?:reject\w*|not (?:be )?accept\w*|unacceptable|not allowed|not permitted|fail\w*|refus\w*)\b")
_FLAG = re.compile(r"\b(?:flag\w*|review\w*|hold|held|check\w*|manual inspection)\b")
_ACCEPT = re.compile(r"\b(?:accept\w*|allowed|permitted|tolerated|ignored?)\b")
_SENTENCES = re.compile(r"[^.;\n]+(?:\.(?=\d)[^.;\n]*)*")


# ---- what Lyzr (or the template) returns: strict, all strings, no floats --------------------

class DraftRuleWire(BaseModel):
    defect_type: str = Field(max_length=64)
    action: str = Field(max_length=16)  # "reject" | "flag" | "accept" | "" (not stated)
    max_area_pct: str = Field(max_length=16)  # "2" or "" (no area limit)
    max_count: str = Field(max_length=8)  # "3" or "" (no count limit)
    quote: str = Field(max_length=300)  # the buyer's sentence the rule comes from


class RuleDraftReply(BaseModel):
    rules: list[DraftRuleWire] = Field(max_length=MAX_RULES)
    notes: str = Field(max_length=2000)


# ---- what the owner gets -------------------------------------------------------------------

class DraftRule(BaseModel):
    defect_type: str
    action: Literal["reject", "flag", "accept"] | None
    max_area_pct: SixDec | None
    max_count: int | None
    quote: str | None
    status: Literal["ready", "owner_must_enter"]
    problems: list[str]


class RuleDraftOut(BaseModel):
    source: Literal["lyzr", "cached", "template"]
    source_sha256: str  # of the buyer's text exactly as sent, as the rule-set route records it
    allowed_defect_types: list[str]
    rules: list[DraftRule]
    ready_rules: list[Rule]  # the checked rules, ready for POST /products/{id}/rule-sets
    notes: list[str]
    draft_only: Literal[True] = True  # nothing was saved


# ---- the template (no LLM) -----------------------------------------------------------------

def _types_in(sentence: str) -> list[str]:
    seen: list[str] = []
    for w in re.findall(r"[a-z]+", sentence):
        t = _WORD_TO_TYPE.get(w)
        if t and t not in seen:
            seen.append(t)
    return seen


def _action_in(sentence: str) -> str:
    if _REJECT.search(sentence):
        return "reject"
    if _FLAG.search(sentence):
        return "flag"
    if _ACCEPT.search(sentence):
        return "accept"
    return ""


@register_template(AGENT)
def template_draft(facts: dict) -> RuleDraftReply:
    """Sentence by sentence: the defect types named, the first percentage (area limit), a count
    after "more than / at most / up to ...", and the action word. Simple on purpose."""
    rules: list[DraftRuleWire] = []
    notes: list[str] = []
    for raw in _SENTENCES.findall(facts["text"]):
        sentence = raw.strip()
        low = sentence.lower()
        if not sentence:
            continue
        types = _types_in(low)
        pct = _PCT.search(low)
        count = _COUNT.search(low)
        action = _action_in(low)
        if not types:
            if pct or action == "reject":
                notes.append(f'No defect type the operator can record is named in: "{sentence[:160]}"')
            continue
        for t in types:
            rules.append(DraftRuleWire(defect_type=t, action=action, max_area_pct=pct.group(1) if pct else "",
                                       max_count=count.group(1) if count else "", quote=sentence[:300]))
    return RuleDraftReply(rules=rules[:MAX_RULES], notes=" ".join(notes)[:2000])


# ---- the checks (always run) ---------------------------------------------------------------

def numbers_in(text: str) -> set[Decimal]:
    return {Decimal(n) for n in _NUMBER.findall(text)}


def _six(d: Decimal) -> str:
    return f"{d.quantize(Decimal('0.000001')):f}"


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def check(reply: RuleDraftReply, text: str) -> tuple[list[DraftRule], list[str]]:
    out: list[DraftRule] = []
    seen: set[str] = set()
    whole = _norm(text)
    for w in reply.rules[:MAX_RULES]:
        problems: list[str] = []
        # a rule's numbers must come from the sentence it quotes, and that quote from the text:
        # "3" elsewhere in the text ("rev 3") does not make an area limit of 3% grounded
        quote = _norm(w.quote)
        if not quote or quote not in whole:
            problems.append("the quoted sentence is not in the buyer's text")
            allowed_numbers: set[Decimal] = set()
        else:
            allowed_numbers = numbers_in(quote)
        t = w.defect_type.strip().lower()
        if t not in ALLOWED_DEFECT_TYPES:
            problems.append(f'"{w.defect_type[:40]}" is not a defect type the operator screen can record '
                            f"({', '.join(ALLOWED_DEFECT_TYPES)})")
        if t in seen:
            problems.append(f"a rule for {t} is already in this draft: keep one")
        seen.add(t)
        action = w.action.strip().lower() or None
        if action not in (None, "reject", "flag", "accept"):
            problems.append(f'unknown action "{w.action[:20]}"')
            action = None
        if action is None:
            problems.append("the text does not say what to do (reject, hold for review or accept)")
        area: str | None = None
        if w.max_area_pct.strip():
            try:
                v = Decimal(w.max_area_pct.strip().rstrip("%"))
            except InvalidOperation:
                v = None
            if v is None or v not in allowed_numbers:
                problems.append(f'area limit "{w.max_area_pct[:16]}" does not appear in the quoted buyer text')
            elif not Decimal(0) < v <= Decimal(100):
                problems.append("an area limit is a percentage of the inspection region, above 0 and at most 100")
            else:
                area = _six(v)
        count: int | None = None
        if w.max_count.strip():
            c = w.max_count.strip()
            if not c.isdigit() or Decimal(c) not in allowed_numbers:
                problems.append(f'count limit "{c[:8]}" does not appear in the quoted buyer text')
            else:
                count = int(c)
        out.append(DraftRule(defect_type=t, action=action, max_area_pct=area, max_count=count,
                             quote=w.quote.strip() or None, status="owner_must_enter" if problems else "ready",
                             problems=problems))
    notes = [n for n in [reply.notes.strip()] if n]
    if not out:
        notes.append("No rule could be drafted: enter the rules by hand.")
    return out, notes


def draft_rules(source_text: str) -> RuleDraftOut:
    text = source_text.strip()[:MAX_TEXT]
    facts = {"allowed_defect_types": list(ALLOWED_DEFECT_TYPES),
             "units": "max_area_pct is a percentage of the locked inspection region; max_count is per item",
             "actions": ["reject", "flag", "accept"], "text": text}
    payload = {k: v for k, v in facts.items() if k != "text"}  # the text goes as DATA, not facts
    with lyzr_run(AGENT):
        reply, source = run_with_fallback(AGENT, payload, RuleDraftReply, facts, data_text={"buyer_spec": text})
    rules, notes = check(reply, text)
    ready = [Rule(defect_type=r.defect_type, action=r.action, max_area_pct=r.max_area_pct, max_count=r.max_count,
                  source="buyer") for r in rules if r.status == "ready"]
    # the same hash the rule-set route records for this text (services/rules/store.py: NFC, UTF-8)
    digest = hashlib.sha256(unicodedata.normalize("NFC", source_text).encode("utf-8")).hexdigest()
    return RuleDraftOut(source=source, source_sha256=digest,
                        allowed_defect_types=list(ALLOWED_DEFECT_TYPES), rules=rules, ready_rules=ready,
                        notes=notes)
