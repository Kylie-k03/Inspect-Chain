"""Number guard: every number in AI-written text must come from the computed facts. Owner: P3.
P3 Task 4.

numbers_grounded(text, facts) -> bool
ungrounded(text, facts) -> list[str]      the offending tokens, for logs and traces

Facts are what code computed (tool outputs): dicts, lists, tuples, strings, ints, Decimals and
Pydantic models. Floats anywhere in the facts raise TypeError. Numbers written inside fact
strings are allowed values too, e.g. the dispatch reason "defect rate 10.0% (10 of 100)".

Matching a number from the text:
  * a bare integer ("10 items") must equal an allowed value exactly: no rounding, no scaling
  * a decimal or a percentage may be the allowed value rounded to the precision the text
    states, and no wider: 0.0667 allows "6.7%" and "6.67%", not "7.5%"
  * scaling by 100 is used only between percentages and fractions:
      - a percentage in the text ("6.7%") matches a percentage fact as it is, or a fraction
        fact times 100. Fraction facts are six-decimal strings at most 1 ("0.066700");
        percentage facts are numbers written with % in a fact string ("10.0%") and
        six-decimal strings above 1 (the _pct fields, e.g. severity "2.350000")
      - a decimal in the text without % ("0.067") matches any fact as it is, or a
        percentage fact divided by 100
    So "6.7" without % does not match "0.066700", and "10%" does not match a count of 10.

Not numbers (removed before numbers are read):
  * identifiers: serial ids (B014-0057), batch ids (B-014), rule ids (R-stain-v3), model
    versions (pm-3), operator ids (op3), lot ids (LOT-2026-11-014)
  * ISO dates and timestamps (2026-11-26, 2026-11-26T09:14:03.120Z) and clock times (09:14)
  * ordinals ("3rd") and list markers at the start of a line ("1.", "2)", "(3)")
  Identifiers, dates and times must appear verbatim in the facts, so an invented serial id
  is reported too. Ordinals and list markers are ignored.

Separators: "1,250" (comma followed by groups of exactly three digits) is one thousand two
hundred and fifty. A comma followed by any other number of digits is a decimal comma:
"6,7%" is 6.7%.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

# Order matters: list markers, dates and times are tried before identifiers.
# Inside character classes the hyphen is always the LAST character (a literal "-").
_MARKER = r"(?m:^[ \t]*(?:\(\d{1,3}\)|\d{1,3}[.)])(?=\s))"
_DATE = r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?Z?)?"
_TIME = r"\b\d{1,2}:\d{2}(?::\d{2})?\b"
_IDENT = (r"\b(?:[A-Za-z][A-Za-z0-9]*[_/-])+[A-Za-z0-9_/-]*\d[A-Za-z0-9]*\b"  # B-014, B014-0057, R-stain-v3, pm-3
          r"|\b[A-Za-z]+\d[A-Za-z0-9]*\b")  # op3, B014, v3
_ORDINAL = r"\b\d+(?:st|nd|rd|th)\b"
_TOKENS = re.compile(
    f"(?P<marker>{_MARKER})|(?P<date>{_DATE})|(?P<time>{_TIME})|(?P<ident>{_IDENT})|(?P<ord>{_ORDINAL})")
_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:[.,](\d+))?(%?)")
_SIX_DEC = re.compile(r"^\d+\.\d{6}$")

PLAIN, PERCENT, FRACTION = "plain", "percent", "fraction"


def _split(text: str) -> tuple[list[str], str]:
    """(identifier, date and time tokens; the text with every whitelisted token blanked out)."""
    ids: list[str] = []

    def blank(m: re.Match) -> str:
        if m.lastgroup in ("date", "time", "ident"):
            ids.append(m.group(0))
        return " "

    return ids, _TOKENS.sub(blank, text)


def _numbers(text: str) -> list[tuple[str, Decimal, int, bool]]:
    """(token, value, decimals stated, is_percent) for every number in already-split text."""
    out = []
    for m in _NUMBER.finditer(text):
        whole, frac, pct = m.group(1).replace(",", ""), m.group(2), m.group(3)
        value = Decimal(f"{whole}.{frac}" if frac else whole)
        out.append((m.group(0), value, len(frac) if frac else 0, bool(pct)))
    return out


def _collect(facts: Any, strings: list[str], values: list[tuple[Decimal, str]], path: str) -> None:
    if facts is None or isinstance(facts, bool):
        return
    if isinstance(facts, float):
        raise TypeError(f"float in facts at {path or '<root>'}: facts must be ints, Decimals or "
                        "six-decimal strings")
    if isinstance(facts, (int, Decimal)):
        values.append((Decimal(facts), PLAIN))
    elif isinstance(facts, str):
        strings.append(facts)
        if _SIX_DEC.match(facts):  # rates are fractions <= 1; larger ones are _pct fields
            d = Decimal(facts)
            values.append((d, FRACTION if d <= 1 else PERCENT))
            return
        _, rest = _split(facts)
        values.extend((v, PERCENT if pct else PLAIN) for _, v, _, pct in _numbers(rest))
    elif isinstance(facts, dict):
        for k, v in facts.items():
            strings.append(str(k))  # keys may name identifiers; their digits are not values
            _collect(v, strings, values, f"{path}.{k}" if path else str(k))
    elif isinstance(facts, (list, tuple)):
        for i, v in enumerate(facts):
            _collect(v, strings, values, f"{path}[{i}]")
    elif hasattr(facts, "model_dump"):  # a Pydantic tool output
        _collect(facts.model_dump(mode="json"), strings, values, path)
    else:
        raise TypeError(f"unsupported fact type {type(facts).__name__} at {path or '<root>'}")


def _candidates(values: list[tuple[Decimal, str]], is_pct: bool) -> list[Decimal]:
    if is_pct:  # a percentage: a percentage fact as is, or a fraction fact x 100
        return ([v for v, kind in values if kind == PERCENT]
                + [v * 100 for v, kind in values if kind == FRACTION])
    # a decimal without %: any fact as is, or a percentage fact / 100
    return [v for v, _ in values] + [v / 100 for v, kind in values if kind == PERCENT]


def _rounds_to(candidate: Decimal, value: Decimal, places: int) -> bool:
    q = Decimal(1).scaleb(-places)
    try:
        return any(candidate.quantize(q, rounding=r) == value for r in (ROUND_HALF_EVEN, ROUND_HALF_UP))
    except InvalidOperation:  # the candidate is too large for the stated precision
        return False


def ungrounded(text: str, facts: Any) -> list[str]:
    """Tokens in `text` that the facts do not support (an empty list means everything is grounded)."""
    strings: list[str] = []
    values: list[tuple[Decimal, str]] = []
    _collect(facts, strings, values, "")
    blob = "\n".join(strings)

    ids, rest = _split(text or "")
    bad = [t for t in ids if t not in blob]
    for token, value, places, is_pct in _numbers(rest):
        if places == 0 and not is_pct:  # bare integer: exact only
            ok = any(v == value for v, _ in values)
        else:
            ok = any(_rounds_to(c, value, places) for c in _candidates(values, is_pct))
        if not ok:
            bad.append(token)
    return bad


def numbers_grounded(text: str, facts: Any) -> bool:
    """True when every number, identifier and date in `text` comes from `facts`."""
    return not ungrounded(text, facts)
