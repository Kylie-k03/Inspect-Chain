"""eval/rescan/power_table.md (P3 Task 8): the power table matches a direct calculation.

Every cell is recomputed here with fractions.Fraction, independently of outcome.py's power(),
and the committed file must be exactly what eval/rescan/power_table.py writes.
"""

from __future__ import annotations

import importlib.util
import re
from fractions import Fraction
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "eval" / "rescan" / "power_table.md"
P0, ALPHA = Fraction(3, 100), Fraction(5, 100)
RATES = [Fraction(2, 100), Fraction(5, 100), Fraction(10, 100), Fraction(20, 100), Fraction(30, 100)]


def _script():
    spec = importlib.util.spec_from_file_location("power_table", ROOT / "eval" / "rescan" / "power_table.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tail(n: int, p: Fraction, k: int) -> Fraction:
    return sum((comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1)), Fraction(0))


def six(x: Fraction) -> str:
    """Six decimals, banker's rounding, from an exact fraction."""
    q, r = divmod(x.numerator * 10**6, x.denominator)
    if 2 * r > x.denominator or (2 * r == x.denominator and q % 2):
        q += 1
    return f"{q // 10**6}.{q % 10**6:06d}"


def table_rows() -> dict[int, list[str]]:
    rows = {}
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells and cells[0].isdigit():
            rows[int(cells[0])] = cells[1:]
    return rows


def test_the_file_is_what_the_script_writes():
    assert TABLE.read_text(encoding="utf-8") == _script().render()
    assert _script().main(["--check"]) == 0


def test_every_cell_matches_a_direct_calculation():
    rows = table_rows()
    assert sorted(rows) == list(range(5, 11))
    for n, cells in rows.items():
        k0 = next(k for k in range(1, n + 1) if tail(n, P0, k) < ALPHA)
        expected = [str(k0), six(tail(n, P0, k0)), six(tail(n, P0, k0 - 1))]
        expected += [six(tail(n, p, k0)) for p in RATES]  # power: P(X >= k0 | true rate)
        assert cells == expected, n


def test_the_table_is_labelled_an_illustration_and_not_measured():
    text = TABLE.read_text(encoding="utf-8")
    assert "ILLUSTRATION grid" in text and "not measured" in text
    assert "small-sample check" in text
    assert not re.search(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", text, re.I)
