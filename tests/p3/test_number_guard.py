"""agents/number_guard.py (P3 Task 4): every number in AI-written text must come from the facts.

Covers the two Task 4 "Cases that break" items that belong to the guard (rounding; ids and
dates are not numbers). The other four Task 4 items belong to lyzr_client.py.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import BaseModel

from backend.app.agents import number_guard as ng
from backend.app.agents.number_guard import numbers_grounded, ungrounded

RATE = {"defect_rate": "0.066700"}


# ---- Task 4 case 1: rounding --------------------------------------------------------------

def test_rounded_percentage_of_a_fraction_passes():
    assert numbers_grounded("Defect rate 6.7%.", RATE)


def test_more_precise_rounding_also_passes():
    assert numbers_grounded("Defect rate 6.67%.", RATE)


def test_rounding_wider_than_the_stated_precision_fails():
    assert ungrounded("Defect rate 7.5%.", RATE) == ["7.5%"]


def test_rounding_to_one_more_unit_fails():
    assert not numbers_grounded("Defect rate 6.8%.", RATE)


# ---- Task 4 case 2: identifiers and dates are not numbers --------------------------------

@pytest.mark.parametrize("token", [
    "B014-0057",                    # serial id
    "B-014",                        # batch id
    "R-stain-v3",                   # rule id
    "pm-3",                         # model version
    "op3",                          # operator id
    "LOT-2026-11-014",              # lot id
    "2026-11-26",                   # ISO date
    "2026-11-26T09:14:03.120Z",     # ISO timestamp
])
def test_identifiers_and_dates_from_the_facts_are_not_numbers(token):
    facts = {"serial": "B014-0057", "batch": "B-014", "rule": "R-stain-v3", "model": "pm-3",
             "operator": "op3", "lot": "LOT-2026-11-014", "at": "2026-11-26T09:14:03.120Z"}
    assert ungrounded(f"See {token} for details.", facts) == []


def test_a_sentence_full_of_identifiers_passes():
    facts = {"batch_id": "B-014", "serial": "B014-0057", "rule_id": "R-stain-v3", "model": "pm-3",
             "fail": 10, "scanned": 100, "at": "2026-11-26T09:14:03.120Z"}
    text = ("Batch B-014 (model pm-3) failed 10 of 100 items on 2026-11-26; "
            "B014-0057 was rejected under R-stain-v3.")
    assert ungrounded(text, facts) == []


def test_ordinals_and_list_markers_are_not_numbers():
    text = "1. The 3rd operator overrode FAIL calls.\n2) Review them.\n(3) Then sign."
    assert ungrounded(text, {}) == []


def test_an_invented_serial_id_is_reported():
    assert ungrounded("Item B014-0999 looks damaged.", {"serial": "B014-0057"}) == ["B014-0999"]


# ---- the guard itself ---------------------------------------------------------------------

def test_an_invented_number_is_blocked_and_reported():
    facts = {"scanned": 100, "fail": 10}
    assert not numbers_grounded("10 of 100 failed and 37 were reworked.", facts)
    assert ungrounded("10 of 100 failed and 37 were reworked.", facts) == ["37"]


def test_numbers_inside_fact_strings_count():
    facts = {"dispatch": {"reasons": ["defect rate 10.0% (10 of 100) above limit 5.0%"]}}
    assert ungrounded("Defect rate 10.0% is above the 5.0% limit: 10 of 100 failed.", facts) == []


def test_numbers_in_nested_dicts_and_lists_count():
    facts = {"operators": [{"id": "op1", "scans": 34}, {"id": "op3", "stats": {"overrides": [2, 5]}}]}
    assert ungrounded("op3 overrode 2 of 5 FAIL calls; op1 made 34 scans.", facts) == []


def test_pydantic_tool_outputs_count():
    class OverrideStats(BaseModel):
        operator_id: str
        overridden: int
        rate: str

    out = OverrideStats(operator_id="op3", overridden=2, rate="0.400000")
    assert ungrounded("op3 overrode 2 calls (40%).", [out]) == []


def test_decimals_and_ints_are_accepted_as_facts():
    assert numbers_grounded("Rate 0.25, count 4.", {"rate": Decimal("0.25"), "count": 4})


@pytest.mark.parametrize("facts", [0.1, {"rate": 0.0667}, {"a": [1, 2.0]}, ("x", {"y": 3.5})])
def test_a_float_anywhere_in_the_facts_raises(facts):
    with pytest.raises(TypeError, match="float in facts"):
        numbers_grounded("anything", facts)


def test_bare_integer_matches_only_exactly():
    assert ungrounded("10 items failed.", {"defect_rate": "0.100000"}) == ["10"]
    assert numbers_grounded("10 items failed.", {"defect_rate": "0.100000", "fail": 10})


def test_bare_integer_is_never_rounded():
    assert ungrounded("7 items", {"rate_pct": "6.670000"}) == ["7"]


def test_a_count_does_not_support_a_percentage():
    assert ungrounded("10% failed.", {"fail": 10}) == ["10%"]


def test_wrong_x100_scaling_is_rejected():
    # 6.7 without a % sign is not the fraction 0.0667, and 0.067% is not 6.67%
    assert ungrounded("Defect rate 6.7.", RATE) == ["6.7"]
    assert ungrounded("Defect rate 0.067%.", RATE) == ["0.067%"]


def test_percent_in_text_matches_fraction_in_facts():
    assert numbers_grounded("Coverage 100%, defect rate 10.0%.",
                            {"coverage": "1.000000", "defect_rate": "0.100000"})


def test_fraction_in_text_matches_percent_in_facts():
    assert numbers_grounded("The defect rate was 0.1 against a limit of 0.05.",
                            {"reason": "defect rate 10.0% above limit 5.0%"})


def test_roi_percentage_fields_match_as_percentages():
    assert numbers_grounded("Stain area 2.35% of the ROI.", {"severity_pct": "2.350000"})


def test_empty_text_passes():
    assert numbers_grounded("", {"fail": 10}) and ungrounded("", {}) == []


def test_text_without_numbers_passes():
    assert numbers_grounded("Operator overrides look unusual; please review.", {})


def test_thousands_separators_are_read_as_one_number():
    assert numbers_grounded("1,250 items were scanned.", {"scanned": 1250})
    assert ungrounded("1,250 items were scanned.", {"scanned": 1}) == ["1,250"]


def test_decimal_comma_is_read_as_a_decimal_point():
    assert numbers_grounded("Defect rate 6,7%.", RATE)
    assert ungrounded("Defect rate 7,5%.", RATE) == ["7,5%"]


# ---- regression: hyphen inside a character class ------------------------------------------

def _middle_hyphens(pattern: str) -> list[str]:
    """Character classes in `pattern` with an unescaped hyphen that is neither first nor last
    and is not part of an ordinary range such as a-z, A-Z or 0-9."""
    import re

    bad = []
    for cls in re.findall(r"(?<!\\)\[((?:\\.|[^\]\\])*)\]", pattern):
        body = re.sub(r"\\.", "", cls.lstrip("^"))  # escaped characters are fine
        body = re.sub(r"[a-z]-[a-z]|[A-Z]-[A-Z]|[0-9]-[0-9]", "R", body)  # ordinary ranges -> one placeholder
        if "-" in body.strip("-"):
            bad.append(cls)
    return bad


def test_hyphens_in_character_classes_are_first_or_last():
    """Regression: the first version had [A-Za-z0-9-_/]. A hyphen between other characters
    reads as a range in some regex engines (here it would be 9.._, which includes : ; = ? @).
    Every class must put a literal hyphen first or last, or escape it."""
    assert _middle_hyphens(r"[A-Za-z0-9-_/]") == ["A-Za-z0-9-_/"]  # the checker sees the old form
    for name in ("_MARKER", "_DATE", "_TIME", "_IDENT", "_ORDINAL"):
        assert _middle_hyphens(getattr(ng, name)) == [], name
    assert _middle_hyphens(ng._NUMBER.pattern) == []


def test_identifiers_stop_at_punctuation():
    """Whatever the engine, "B-014=999" is an identifier followed by a number to check."""
    import re

    ident = re.compile(ng._IDENT)
    assert ident.fullmatch("B-014=999") is None
    assert ident.fullmatch("R-stain-v3") and ident.fullmatch("B014-0057")
    assert ungrounded("B-014=999", {"batch_id": "B-014"}) == ["999"]
    assert ungrounded("B-014:999", {"batch_id": "B-014"}) == ["999"]
