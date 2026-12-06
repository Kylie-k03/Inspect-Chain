"""Report charts as inline SVG. Owner: P3 (Task 2).

defect_mix_svg(defect_mix) -> str | None       horizontal bars, from the SIGNED manifest
hourly_svg(records) -> str | None              scans and final FAILs per hour of day (UTC)

Hand-written SVG instead of matplotlib: no new dependency, no fonts to install on the demo
laptop, identical output on every machine, and it prints sharply in the PDF. Every label is a
count from the data; the axis scale is linear from zero. None means "nothing to draw" (the
template says so in words instead).
"""

from __future__ import annotations

from collections import Counter
from html import escape
from typing import Any

INK = "#1d2329"
MUTED = "#57606a"
GRID = "#d0d7de"
BAR = "#9a3412"  # FAIL items
SCAN = "#94a3b8"  # all scans


def _ticks(top_val: int) -> list[int]:
    """Whole-number ticks from 0 to top_val (a count axis never shows 1.25)."""
    step = max(1, top_val // 5 if str(top_val)[0] in "15" else top_val // 4)
    return list(range(0, top_val + 1, step))


def _nice_max(n: int) -> int:
    """Smallest of 1, 2, 5, 10, 20, 50, ... that is >= n (at least 1)."""
    step = 1
    while True:
        for m in (1, 2, 5):
            if m * step >= n:
                return m * step
        step *= 10


def defect_mix_svg(defect_mix: dict[str, int]) -> str | None:
    items = sorted(((t, n) for t, n in defect_mix.items() if n > 0), key=lambda kv: (-kv[1], kv[0]))
    if not items:
        return None
    label_w, bar_w, row_h, top = 150, 360, 26, 8
    top_val = _nice_max(max(n for _, n in items))
    height = top + row_h * len(items) + 28
    width = label_w + bar_w + 50
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" role="img" aria-label="FAIL items by defect type">']
    for v in _ticks(top_val):
        x = label_w + bar_w * v // top_val
        parts.append(f'<line x1="{x}" y1="{top}" x2="{x}" y2="{top + row_h * len(items)}" stroke="{GRID}"/>')
        parts.append(f'<text x="{x}" y="{height - 8}" font-size="11" fill="{MUTED}" text-anchor="middle">'
                     f'{v}</text>')
    for i, (t, n) in enumerate(items):
        y = top + i * row_h
        w = max(2, bar_w * n // top_val)
        parts.append(f'<text x="{label_w - 8}" y="{y + 17}" font-size="12" fill="{INK}" text-anchor="end">'
                     f'{escape(t)}</text>')
        parts.append(f'<rect x="{label_w}" y="{y + 5}" width="{w}" height="{row_h - 10}" fill="{BAR}"/>')
        parts.append(f'<text x="{label_w + w + 6}" y="{y + 17}" font-size="12" fill="{INK}">{n}</text>')
    parts.append("</svg>")
    return "".join(parts)


def hourly_svg(records: list[dict[str, Any]]) -> str | None:
    """Scans (grey) and final FAILs (red) per UTC hour, for the hours the batch ran."""
    if not records:
        return None
    hours = [int(r["timestamp"][11:13]) for r in records]
    fails = Counter(int(r["timestamp"][11:13]) for r in records if r["final_verdict"] == "fail")
    scans = Counter(hours)
    lo, hi = min(hours), max(hours)
    span = list(range(lo, hi + 1))
    col, plot_h, left, top = 34, 140, 36, 10
    top_val = _nice_max(max(scans.values()))
    width = left + col * len(span) + 10
    height = top + plot_h + 40
    base = top + plot_h
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" role="img" aria-label="Scans and FAIL items by hour of day, UTC">']
    for v in _ticks(top_val):
        y = base - plot_h * v // top_val
        parts.append(f'<line x1="{left}" y1="{y}" x2="{width - 10}" y2="{y}" stroke="{GRID}"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 4}" font-size="11" fill="{MUTED}" text-anchor="end">'
                     f'{v}</text>')
    for i, h in enumerate(span):
        x = left + i * col + 4
        s_h = plot_h * scans[h] // top_val
        f_h = plot_h * fails[h] // top_val
        if scans[h]:
            parts.append(f'<rect x="{x}" y="{base - s_h}" width="{col - 8}" height="{s_h}" fill="{SCAN}">'
                         f'<title>{h:02d}:00 UTC: {scans[h]} scans, {fails[h]} FAIL</title></rect>')
        if fails[h]:
            parts.append(f'<rect x="{x}" y="{base - f_h}" width="{col - 8}" height="{max(2, f_h)}" fill="{BAR}"/>')
        parts.append(f'<text x="{x + (col - 8) // 2}" y="{base + 14}" font-size="11" fill="{MUTED}" '
                     f'text-anchor="middle">{h:02d}</text>')
    parts.append(f'<text x="{left}" y="{height - 6}" font-size="11" fill="{MUTED}">hour of day (UTC); '
                 f'grey = scans, red = final FAIL</text>')
    parts.append("</svg>")
    return "".join(parts)
