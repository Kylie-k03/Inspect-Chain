"""Evaluate the detector on a labelled dataset (P1 Task 10). Owner: P1.

    python scripts/eval.py --data data/samples                     # real photos (Task 1)
    python scripts/eval.py --data data/samples --human data/samples/human_baseline.csv
    python scripts/eval.py --data data/synth                       # rehearsal on synthetic photos

Runs the REAL pipeline (quality gate, alignment, PatchCore, held-out calibration) in a
temporary data folder: setup photos build the model, every test photo is scored ONCE, limit
samples are checked. Writes <data>/eval_report.md and <data>/eval_report.json.

The test split must be touched once: every run is logged in <data>/eval_runs.jsonl and later
runs on the same test split are marked in the report. Report the first run's numbers.

Bands: PASS (score <= pass threshold), UNSURE (<= unsure threshold, a person decides),
FAIL. A defect in PASS is an ESCAPE (the costly error); a good item in FAIL is a false reject.
Rates come with Wilson 95% intervals, because the test set is small.

Human baseline (--human): CSV with item_id, inspector, verdict (pass/fail), seconds. Each
inspector's escapes, false rejects and time per item are shown next to the system's.

capture.json (optional, written by synth_defects.py; write one for the real rig):
    {"card_box": [x, y, w, h], "roi": {"x":..,"y":..,"w":..,"h":..,"ref_width":..,"ref_height":..},
     "input_size": 224}
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BANDS = ("pass", "unsure", "fail")
SIZE_BUCKETS = ((0.0, 1.0, "< 1% of item"), (1.0, 3.0, "1-3%"), (3.0, float("inf"), "> 3%"))


# ---- statistics (pure, tested) ------------------------------------------------------------------

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson interval for k successes in n trials."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def auroc(good: list[float], bad: list[float]) -> float | None:
    if not good or not bad:
        return None
    wins = sum((b > g) + 0.5 * (b == g) for b in bad for g in good)
    return wins / (len(good) * len(bad))


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": (k / n) if n else None, "ci95": [lo, hi]}


def pct(r: dict) -> str:
    if not r["n"]:
        return "n/a (0 items)"
    return f"{100 * r['rate']:.1f}% ({r['k']}/{r['n']}; 95% CI {100 * r['ci95'][0]:.1f}-{100 * r['ci95'][1]:.1f}%)"


def size_bucket(area: float) -> str:
    return next(name for lo, hi, name in SIZE_BUCKETS if lo <= area < hi)


def summarize(items: list[dict]) -> dict:
    """items: {label, band (or None when the gate refused), score, defect_type, area, lighting}."""
    scored = [i for i in items if i["band"] is not None]
    good = [i for i in scored if i["label"] == "good"]
    bad = [i for i in scored if i["label"] == "defect"]
    out = {
        "n_items": len(items), "n_scored": len(scored), "gate_refused": rate(len(items) - len(scored), len(items)),
        "good": {b: rate(sum(i["band"] == b for i in good), len(good)) for b in BANDS},
        "defect": {b: rate(sum(i["band"] == b for i in bad), len(bad)) for b in BANDS},
        "auroc": auroc([i["score"] for i in good], [i["score"] for i in bad]),
    }
    out["escape_rate"] = out["defect"]["pass"]
    out["false_reject_rate"] = out["good"]["fail"]
    out["review_rate"] = rate(sum(i["band"] == "unsure" for i in scored), len(scored))
    groups: dict[str, dict[str, list]] = {"defect_type": defaultdict(list), "size": defaultdict(list),
                                          "lighting": defaultdict(list)}
    for i in bad:
        groups["defect_type"][i["defect_type"] or "?"].append(i)
        groups["size"][size_bucket(i["area"])].append(i)
    for i in scored:
        groups["lighting"][i["lighting"] or "?"].append(i)
    out["defects_caught_by_type"] = {k: rate(sum(i["band"] != "pass" for i in v), len(v)) for k, v in sorted(groups["defect_type"].items())}
    out["defects_caught_by_size"] = {k: rate(sum(i["band"] != "pass" for i in v), len(v)) for k, v in groups["size"].items()}
    out["capability"] = detection_limit(items)
    out["by_lighting"] = {
        k: {"escapes": rate(sum(i["band"] == "pass" for i in v if i["label"] == "defect"), sum(i["label"] == "defect" for i in v)),
            "false_rejects": rate(sum(i["band"] == "fail" for i in v if i["label"] == "good"), sum(i["label"] == "good" for i in v))}
        for k, v in sorted(groups["lighting"].items())}
    sev = [(i["severity"], i["area"]) for i in bad if i["band"] != "pass" and i.get("severity") is not None and i["area"] > 0]
    if sev:
        errs = [s - a for s, a in sev]
        out["severity"] = {"n": len(sev), "mean_error_pct_points": statistics.fmean(errs),
                           "mean_abs_error_pct_points": statistics.fmean(abs(e) for e in errs),
                           "correlation": statistics.correlation([s for s, _ in sev], [a for _, a in sev]) if len(sev) > 2 else None}
    return out


def detection_limit(items: list[dict], min_n: int = 5) -> dict:
    """Capability: the smallest labelled defect area from which EVERY scored defect at or above it
    was caught (UNSURE or FAIL), with at least min_n such defects. None when there is no such size."""
    bad = sorted((i for i in items if i["label"] == "defect" and i["band"] is not None and i["area"] > 0),
                 key=lambda i: i["area"])
    missed = [i["area"] for i in bad if i["band"] == "pass"]
    largest_missed = max(missed) if missed else None
    above = [i for i in bad if largest_missed is None or i["area"] > largest_missed]
    if len(above) < min_n:
        return {"limit_pct": None, "n_at_or_above": len(above), "largest_missed_pct": largest_missed}
    return {"limit_pct": above[0]["area"], "n_at_or_above": len(above), "largest_missed_pct": largest_missed}


def human_summary(rows: list[dict], truth: dict[str, str]) -> dict:
    """rows: item_id, inspector, verdict, seconds. truth: item_id -> good/defect."""
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["item_id"] in truth:
            by[r["inspector"]].append(r)
    out = {}
    for who, rs in sorted(by.items()):
        bad = [r for r in rs if truth[r["item_id"]] == "defect"]
        good = [r for r in rs if truth[r["item_id"]] == "good"]
        secs = [float(r["seconds"]) for r in rs if r.get("seconds")]
        out[who] = {"escapes": rate(sum(r["verdict"] == "pass" for r in bad), len(bad)),
                    "false_rejects": rate(sum(r["verdict"] == "fail" for r in good), len(good)),
                    "seconds_per_item": statistics.median(secs) if secs else None}
    return out


# ---- running the pipeline -----------------------------------------------------------------------

def run(data: Path, input_size: int) -> tuple[dict, list[dict], list[dict], dict]:
    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="eval_")
    os.environ.setdefault("APP_ENV", "test")
    from decimal import Decimal

    from backend.app.core.errors import DomainError
    from backend.app.db.models_core import Product
    from backend.app.db.session import WriteSession
    from backend.app.services.vision import calibration, impl
    from backend.app.services.vision.testing import make_product

    rows = list(csv.DictReader((data / "metadata.csv").open(encoding="utf-8")))
    cap_file = data / "capture.json"
    cap = json.loads(cap_file.read_text(encoding="utf-8")) if cap_file.exists() else {}
    make_product("P-EVAL", input_size=int(cap.get("input_size", input_size)))
    with WriteSession.begin() as s:
        p = s.get(Product, "P-EVAL")
        cfg = {"input_size": int(cap.get("input_size", input_size))}
        if cap.get("card_box"):
            cfg["card_box"] = cap["card_box"]
        p.capture_config_json = json.dumps(cfg)
        p.roi_json = json.dumps(cap["roi"]) if cap.get("roi") else None

    refused_setup = []
    for r in rows:
        if r["split"] == "setup" and r["label"] == "good":
            try:
                impl.add_sample("U-TEST", "P-EVAL", (data / r["file"]).read_bytes(), "eval")
            except DomainError as e:
                refused_setup.append({"file": r["file"], "why": (e.details or {}).get("messages") or e.message})
    t0 = time.perf_counter()
    t = impl.train("P-EVAL")
    fit_s = time.perf_counter() - t0

    def score(r: dict) -> dict:
        s0 = time.perf_counter()
        det, *_ = impl.score_for_scan([(data / r["file"]).read_bytes()], t.model_version, t.threshold_pass)
        ms = 1000 * (time.perf_counter() - s0)
        area = float(r["defect_area_pct_roi"] or 0)
        if not det.ok:
            return {"file": r["file"], "item_id": r["item_id"], "label": r["label"], "band": None, "score": None,
                    "defect_type": r["defect_type"], "area": area, "lighting": r["lighting"], "ms": ms,
                    "gate": det.gate.messages, "limit_kind": r.get("limit_kind")}
        sev = float(sum((Decimal(x.area_pct_of_roi) for x in det.regions), Decimal(0)))
        return {"file": r["file"], "item_id": r["item_id"], "label": r["label"],
                "band": calibration.band(det.score, t.threshold_pass, t.threshold_unsure),
                "score": float(det.score), "severity": sev, "defect_type": r["defect_type"], "area": area,
                "lighting": r["lighting"], "ms": ms, "limit_kind": r.get("limit_kind")}

    test = [score(r) for r in rows if r["split"] == "test"]
    limits = [score(r) for r in rows if r["split"] == "limit"]
    meta = {"thresholds": t.model_dump(mode="json"), "fit_seconds": fit_s, "refused_setup": refused_setup,
            "backbone": os.environ.get("VISION_BACKBONE", "resnet18"),
            "synthetic": bool(rows) and all("synthetic" in (r.get("notes") or "") for r in rows)}
    return meta, test, limits, {r["item_id"]: r["label"] for r in rows if r["split"] == "test"}


def limit_pairs(limits: list[dict]) -> list[dict]:
    by_type: dict[str, dict[str, dict]] = defaultdict(dict)
    for i in limits:
        if i["limit_kind"]:
            by_type[i["defect_type"]][i["limit_kind"]] = i
    out = []
    for kind, pair in sorted(by_type.items()):
        ok_item, bad_item = pair.get("worst_acceptable"), pair.get("least_unacceptable")
        # buyer rules decide on AREA (severity), so the boundary pair must be ordered by measured
        # area; the score says how unusual an item is, not how big its defect is
        ordered = (ok_item and bad_item and ok_item.get("severity") is not None and bad_item.get("severity") is not None
                   and bad_item["severity"] > ok_item["severity"])
        out.append({"defect_type": kind, "worst_acceptable": ok_item, "least_unacceptable": bad_item,
                    "ordered": bool(ordered)})
    return out


def report_md(meta: dict, s: dict, limits: list[dict], humans: dict | None, run_no: int, test: list[dict]) -> str:
    t = meta["thresholds"]
    lat = sorted(i["ms"] for i in test)
    L = [f"# Detector evaluation{' (SYNTHETIC PHOTOS: not an accuracy result)' if meta['synthetic'] else ''}", ""]
    if run_no > 1:
        L += [f"> **Run {run_no} on this test split.** The test set should be used once: report run 1.", ""]
    L += [f"Backbone {meta['backbone']}; model `{t['model_version']}` from {t['n_samples']} setup samples "
          f"(built + calibrated in {meta['fit_seconds']:.1f} s). Thresholds: PASS ≤ {t['threshold_pass']}, "
          f"UNSURE ≤ {t['threshold_unsure']} ({t['status']}).", ""]
    if meta["refused_setup"]:
        L += [f"{len(meta['refused_setup'])} setup photos were refused by the quality gate (see JSON).", ""]
    L += ["## Headline", "", "| Measure | Value |", "|---|---|",
          f"| Escapes: defective items in PASS | {pct(s['escape_rate'])} |",
          f"| False rejects: good items in FAIL | {pct(s['false_reject_rate'])} |",
          f"| Sent to a person (UNSURE) | {pct(s['review_rate'])} |",
          f"| Refused by the quality gate | {pct(s['gate_refused'])} |",
          f"| AUROC good vs defective | {s['auroc']:.3f} |" if s["auroc"] is not None else "| AUROC | n/a |",
          f"| Scan time, 1 frame | median {statistics.median(lat):.0f} ms |" if lat else "| Scan time | n/a |", "",
          "## Where items landed", "", "| | PASS | UNSURE | FAIL |", "|---|---|---|---|"]
    for label in ("good", "defect"):
        L.append(f"| {label} | " + " | ".join(pct(s[label][b]) for b in BANDS) + " |")
    L += ["", "## Defects caught (UNSURE or FAIL)", "", "| Group | Caught |", "|---|---|"]
    L += [f"| type: {k} | {pct(v)} |" for k, v in s["defects_caught_by_type"].items()]
    L += [f"| size: {k} | {pct(v)} |" for k, v in s["defects_caught_by_size"].items()]
    cap = s["capability"]
    L += ["", "## Capability (detection limit)", ""]
    if cap["limit_pct"] is not None:
        missed = (f"; the largest defect missed was {cap['largest_missed_pct']:.2f}%"
                  if cap["largest_missed_pct"] is not None else "; none was missed")
        L += [f"Every defect of **{cap['limit_pct']:.2f}% of the item or larger** was caught "
              f"({cap['n_at_or_above']} defects){missed}. Enter this as the product's detection limit in "
              f"Setup: reports then say that smaller defects may be missed."]
    else:
        L += [f"No reliable limit yet: fewer than 5 caught defects above the largest miss "
              f"({cap['largest_missed_pct']}%). Add more defective test items."]
    L += ["", "## By lighting", "", "| Lighting | Escapes | False rejects |", "|---|---|---|"]
    L += [f"| {k} | {pct(v['escapes'])} | {pct(v['false_rejects'])} |" for k, v in s["by_lighting"].items()]
    if s.get("severity"):
        sv = s["severity"]
        corr = f"{sv['correlation']:.2f}" if sv["correlation"] is not None else "n/a"
        L += ["", "## Severity (measured area vs labelled area, % of item)", "",
              f"{sv['n']} caught defects: mean error {sv['mean_error_pct_points']:+.2f} points, "
              f"mean absolute error {sv['mean_abs_error_pct_points']:.2f} points, correlation {corr}."]
    if limits:
        L += ["", "## Limit samples (worst acceptable vs least unacceptable)", "",
              "Measured area (% of item) decides the buyer boundary, so the pair must be ordered by area.", "",
              "| Type | Worst acceptable | Least unacceptable | Ordered by area |", "|---|---|---|---|"]
        for p in limits:
            f = lambda i: (f"area {i['severity']:.2f}% (labelled {i['area']:.2f}%), score {i['score']:.3f}"  # noqa: E731
                           if i and i["score"] is not None else "not scored")
            L.append(f"| {p['defect_type']} | {f(p['worst_acceptable'])} | {f(p['least_unacceptable'])} | "
                     f"{'yes' if p['ordered'] else '**no**'} |")
    if humans:
        L += ["", "## Human baseline (same test items)", "", "| Inspector | Escapes | False rejects | Seconds per item |",
              "|---|---|---|---|", f"| system (UNSURE counts as caught) | {pct(s['escape_rate'])} | {pct(s['false_reject_rate'])} | "
              f"{statistics.median(lat) / 1000:.2f} |" if lat else ""]
        L += [f"| {who} | {pct(h['escapes'])} | {pct(h['false_rejects'])} | "
              f"{h['seconds_per_item']:.1f} |" if h["seconds_per_item"] is not None else
              f"| {who} | {pct(h['escapes'])} | {pct(h['false_rejects'])} | n/a |" for who, h in humans.items()]
    L += ["", "Escapes and false rejects are counted on scored items only; refused photos are retaken in practice."]
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=ROOT / "data" / "samples")
    ap.add_argument("--human", type=Path, help="human baseline CSV: item_id, inspector, verdict, seconds")
    ap.add_argument("--input-size", type=int, default=224)
    ap.add_argument("--backbone", default=None, help="resnet18 (default) or wide_resnet50_2")
    args = ap.parse_args()
    if args.backbone:
        os.environ["VISION_BACKBONE"] = args.backbone

    meta_bytes = (args.data / "metadata.csv").read_bytes()
    split_id = hashlib.sha256(meta_bytes).hexdigest()
    log = args.data / "eval_runs.jsonl"
    previous = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()] if log.exists() else []
    run_no = 1 + sum(p.get("metadata_sha256") == split_id for p in previous)

    meta, test, limits, truth = run(args.data, args.input_size)
    s = summarize(test)
    pairs = limit_pairs(limits)
    humans = human_summary(list(csv.DictReader(args.human.open(encoding="utf-8"))), truth) if args.human else None

    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "metadata_sha256": split_id, "run": run_no,
                            "model_version": meta["thresholds"]["model_version"]}) + "\n")
    md = report_md(meta, s, pairs, humans, run_no, test)
    (args.data / "eval_report.md").write_text(md, encoding="utf-8")
    (args.data / "eval_report.json").write_text(json.dumps({"meta": meta, "summary": s, "limits": pairs, "humans": humans,
                                                            "items": test, "run": run_no}, indent=2, default=str),
                                                encoding="utf-8")
    print(md)
    if run_no > 1:
        print(f"WARNING: run {run_no} on this test split; report the first run.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
