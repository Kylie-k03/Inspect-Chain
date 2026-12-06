"""Which detector configuration to use, from several evaluation runs (P3 Task 6, advisor).

    python scripts/eval.py --data data/samples --backbone resnet18
    python scripts/eval.py --data data/samples_wide --backbone wide_resnet50_2
    python scripts/advise_config.py data/samples data/samples_wide

Each argument is a folder holding an eval_report.json (or the file itself). Code picks the
configuration (fewest escapes, then false rejects, then items sent to a person, then scan time);
the Lyzr "advisor" agent only writes the explanation, and without Lyzr a template does. Nothing
is changed: the owner applies the choice in Setup.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.agents.experiment_advisor import advise  # noqa: E402


def load(arg: str) -> tuple[str, dict]:
    p = Path(arg)
    f = p / "eval_report.json" if p.is_dir() else p
    label = p.name if p.is_dir() else p.parent.name
    return label, json.loads(f.read_text(encoding="utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reports", nargs="+", help="folders with eval_report.json, or the files")
    args = ap.parse_args()
    out = advise([load(a) for a in args.reports])
    print(f"Chosen: {out.choice.chosen}   (explanation by {out.source})")
    print(f"Order:  {' > '.join(out.choice.order)}")
    print()
    print(out.explanation.summary)
    print(out.explanation.tradeoffs)
    for w in out.warnings:
        print(f"! {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
