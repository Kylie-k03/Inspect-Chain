"""PatchCore on the real paper-cup photos: train, calibrate, freeze, test. Owner: P1.

    python scripts/patchcore_cups.py dedup-test   # decide test exclusions (hashes only, no scoring)
    python scripts/patchcore_cups.py crops        # contact sheets of the network crops (setup + calib)
    python scripts/patchcore_cups.py train        # build the model from dataset/setup_good ONLY
    python scripts/patchcore_cups.py calibrate    # score calib_good + calib_defect, compare threshold methods
    python scripts/patchcore_cups.py freeze --method B   # fix the thresholds (refuses to run twice)
    python scripts/patchcore_cups.py test         # score the test folders ONCE (logged)
    python scripts/patchcore_cups.py install      # put the product + frozen model into the app (unit U-01)
    python scripts/patchcore_cups.py dryrun       # score dataset/demo_dryrun (not part of the test)
    python scripts/patchcore_cups.py freeze-b2    # write thresholds_b2.json from stored scores (once)
    python scripts/patchcore_cups.py apply-b2     # demo: stricter B2 thresholds for NEW batches of the app's cup product
    python scripts/patchcore_cups.py restore-b    # demo: back to method B for new batches

Uses the app's own vision service (quality gate, item crop, PatchCore, store) in its own data
folder, data/patchcore_cups/ (gitignored; rebuild with `train`). Every folder keeps one role:
  setup_good -> memory bank;  calib_* -> thresholds;  test_* -> final numbers, scored once.
Outputs go to eval/patchcore/. The dataset folder is only read, never written.

--set live (before the command, e.g. `patchcore_cups.py --set live train`): the same steps and
settings for the live-rig product "Paper cup (live rig)": dataset/live_<split>, eval/patchcore_live/,
.work/patchcore_live/, ROI = the whole live frame. `compare` scores the live test frames with the
P-02 model, on a scratch copy of data/patchcore_cups/. dedup-test, dryrun and the B2 commands are
photos-only. The default (--set photos) is unchanged.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "dataset"
OUT = ROOT / "eval" / "patchcore"
WORK = ROOT / "data" / "patchcore_cups"
sys.path.insert(0, str(ROOT))

UNIT, PRODUCT = "U-CUP", "CUP-01"
SPLITS = ("setup_good", "calib_good", "calib_defect", "test_good", "test_defect")
DEFECT_CLASS = "deformed (heavy crush)"
# The photos are 960 x 1280 (portrait); the ROI is the whole frame and the item crop finds the cup.
ROI = {"x": 0, "y": 0, "w": 960, "h": 1280, "ref_width": 960, "ref_height": 1280}
# Product capture settings, chosen on setup + calib photos only (see the report):
#   gray_card off      no card in these photos
#   item_crop on       hand-held photos: find the cup, crop around it
#   align off          poses differ (upright / on its side): a template warp would be wrong
#   min_shadow_ratio 0 the check compares ROI quarters; a black cup with a white rim fails it by design
#   min_sharpness 1    the default (60) rejected about half of the setup/calib photos, dark ones included
CAPTURE = {"gray_card": "off", "item_crop": True, "align": False, "min_shadow_ratio": 0.0,
           "min_sharpness": 1.0, "input_size": 224}
# Test-split exclusion rule, fixed in Stage 1 (before any test scoring): near-identical when
# dHash Hamming distance <= 6 OR 32x32 grayscale correlation >= 0.97.
DHASH_MAX, CORR_MIN = 6, 0.97

# ---- --set: which product/dataset this run works on ----------------------------------------------
SET = "photos"
PREFIX = ""  # dataset folder = DATASET / (PREFIX + split) for the five splits
TEST_TITLE = "Development test, not independent: same 2 physical cups, wood background unseen in training."
P02_OUT, P02_WORK = OUT, WORK  # the photos model (P-02): read by `compare`, never written
PHOTOS_ONLY = {"dedup-test", "dryrun", "freeze-b2", "apply-b2", "restore-b"}
LIVE = {"PREFIX": "live_", "OUT": ROOT / "eval" / "patchcore_live", "WORK": ROOT / ".work" / "patchcore_live",  # outside data/ (gitignored)
        "PRODUCT_NAME": "Paper cup (live rig)",
        "TEST_TITLE": "Development, live rig, not independent: same physical cups across sets",
        "RULE_SOURCE": ("Inspect Chain demo rule (unit, not a buyer specification): a deformed cup (heavy crush) "
                        "is rejected. Detector thresholds are provisional, development only, fitted on the "
                        "calibration defects (eval/patchcore_live/thresholds.json).")}


def use_set(name: str) -> None:
    """Point the module at one product's dataset/eval/work folders. 'photos' = P-02 as before."""
    global SET
    if name == "photos":
        return
    if name != "live":
        raise SystemExit(f"unknown --set {name}")
    SET = name
    globals().update(LIVE)


def _roi() -> dict:
    """photos: the fixed 960x1280 ROI. live: the whole frame of the first live setup image (the
    ROI is scaled to each image, so the whole frame stays the whole frame)."""
    if SET == "photos":
        return ROI
    import cv2

    img = cv2.imread(str(_files("setup_good")[0]))
    h, w = img.shape[:2]
    return {"x": 0, "y": 0, "w": w, "h": h, "ref_width": w, "ref_height": h}


def _env() -> None:
    os.environ["DATA_DIR"] = str(WORK)
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault("VISION_BACKBONE", "resnet18")


def _dir(split: str) -> Path:
    return DATASET / (PREFIX + split if split in SPLITS else split)


def _files(split: str) -> list[Path]:
    d = _dir(split)
    if not d.is_dir():
        raise SystemExit(f"missing folder: {d}")
    files = sorted(p for p in d.iterdir() if p.is_file())
    if not files:
        raise SystemExit(f"empty folder: {d}")
    return files


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _tags() -> dict[tuple[str, str], dict]:
    if SET != "photos" and not (OUT / "tags.csv").exists():
        return {}  # the live frames have no background/pose tags
    with (OUT / "tags.csv").open(encoding="utf-8") as f:
        return {(r["split"], r["file"]): r for r in csv.DictReader(f)}


def _evalmod():
    spec = importlib.util.spec_from_file_location("ic_eval", ROOT / "scripts" / "eval.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _capture():
    from backend.app.schemas.batch import RoiTemplate
    from backend.app.services.capture.config import CaptureConfig, ProductCapture

    return ProductCapture(product_id=PRODUCT, config=CaptureConfig.model_validate(CAPTURE),
                          roi=RoiTemplate.model_validate(_roi()))


def leaked(split: str) -> dict[str, str]:
    """Files of a calib/test split whose bytes equal a setup_good file: {file: setup file}."""
    setup = {_sha(p): p.name for p in _files("setup_good")}
    return {p.name: setup[_sha(p)] for p in _files(split) if _sha(p) in setup}


# ---- dedup-test ----------------------------------------------------------------------------------

def _near(a: Path, b: Path) -> dict:
    import cv2
    import numpy as np

    def load(p):
        return cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)

    ga, gb = load(a), load(b)

    def dh(g):
        s = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA)
        return (s[:, 1:] > s[:, :-1]).flatten()

    sa = cv2.resize(ga, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    sb = cv2.resize(gb, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    ham, corr = int((dh(ga) != dh(gb)).sum()), float(np.corrcoef(sa, sb)[0, 1])
    return {"dhash_hamming": ham, "corr32": round(corr, 4), "near_identical": ham <= DHASH_MAX or corr >= CORR_MIN}


def cmd_dedup_test(_: argparse.Namespace) -> None:
    out = OUT / "test_exclusions.json"
    if out.exists():
        raise SystemExit(f"{out} exists: the test exclusions are fixed and must not change")
    good, defect = _files("test_good"), _files("test_defect")
    named = {"test_defect": "12.51.40 AM (3)", "test_defect_b": "12.51.40 AM (4)"}
    pairs = [("test_good", good[11], good[12], "items 11/12 (named in Stage 1)"),
             ("test_defect", next(p for p in defect if named["test_defect"] in p.name),
              next(p for p in defect if named["test_defect_b"] in p.name), "12.51.40 AM (3)/(4) (named in Stage 1)")]
    decisions, excluded = [], []
    for split, a, b, why in pairs:
        r = _near(a, b)
        drop = b.name if r["near_identical"] else None  # the later file name of the pair is dropped
        if drop:
            excluded.append({"split": split, "file": drop, "kept": a.name})
        decisions.append({"split": split, "a": a.name, "b": b.name, "why_checked": why, **r, "excluded": drop})
    sha_leaks = {s: leaked(s) for s in ("test_good", "test_defect")}
    for s, d in sha_leaks.items():
        excluded += [{"split": s, "file": f, "kept": f"setup_good/{k}", "reason": "same bytes as a setup photo"}
                     for f, k in d.items()]
    doc = {"rule": f"near-identical when dHash Hamming <= {DHASH_MAX} or 32x32 gray correlation >= {CORR_MIN} "
                   "(the Stage 1 rule); the later file name of a pair is excluded",
           "decided_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "scored_before_decision": False,
           "pairs": decisions, "excluded": excluded}
    OUT.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(json.dumps(doc, indent=2))


# ---- crops ---------------------------------------------------------------------------------------

def _sheet(tiles, cols: int):
    import numpy as np

    h, w = tiles[0].shape[:2]
    while len(tiles) % cols:
        tiles.append(np.full((h, w, 3), 255, np.uint8))
    return np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])


def cmd_crops(_: argparse.Namespace) -> None:
    import cv2
    import numpy as np

    from backend.app.services.capture.quality_gate import run_gate

    pc = _capture()
    summary = {}
    for split in ("setup_good", "calib_good", "calib_defect"):
        tiles, rejected = [], []
        for k, p in enumerate(_files(split)):
            d = run_gate(p.read_bytes(), pc)
            if d.roi is None or not d.result.checks.get("item_found") == "pass":
                rejected.append({"file": p.name, "checks": d.result.checks})
                t = np.full((224, 224, 3), 200, np.uint8)
                cv2.putText(t, "NOT FOUND", (20, 112), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
            else:
                t = cv2.resize(d.roi, (224, 224), interpolation=cv2.INTER_AREA)
            t = cv2.copyMakeBorder(t, 0, 22, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))
            ok = "" if d.result.ok else " gate:" + ",".join(c for c, v in d.result.checks.items() if v == "fail")
            cv2.putText(t, f"{k}{ok}", (4, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 200), 1)
            tiles.append(t)
        summary[split] = {"images": len(tiles), "item_not_found": len(rejected), "rejected": rejected}
        cv2.imwrite(str(OUT / f"crops_{split}.jpg"), _sheet(tiles, 8), [cv2.IMWRITE_JPEG_QUALITY, 85])
    (OUT / "crops_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for s, v in summary.items():
        print(f"{s}: {v['images']} images, cup not found {v['item_not_found']}")


# ---- train ---------------------------------------------------------------------------------------

def _setup_product() -> None:
    from backend.app.db.models_core import Product
    from backend.app.db.session import WriteSession
    from backend.app.services.vision.testing import make_product

    make_product(PRODUCT, unit_id=UNIT)
    with WriteSession.begin() as s:
        p = s.get(Product, PRODUCT)
        p.name = PRODUCT_NAME
        p.roi_json = json.dumps(_roi())
        p.capture_config_json = json.dumps(CAPTURE, sort_keys=True)


def cmd_train(args: argparse.Namespace) -> None:
    import shutil

    if WORK.exists():
        if not args.force:
            raise SystemExit(f"{WORK} exists; pass --force to rebuild it from {_dir('setup_good')}")
        shutil.rmtree(WORK)
    _env()
    import numpy as np

    from backend.app.core.errors import DomainError
    from backend.app.services.vision import impl, store

    _setup_product()
    refused, added = [], []
    for p in _files("setup_good"):
        try:
            row = impl.add_sample(UNIT, PRODUCT, p.read_bytes(), "patchcore_cups")
            added.append({"file": p.name, "sample_id": row["sample_id"], "sha256": row["image_sha256"]})
        except DomainError as e:
            refused.append({"file": p.name, "code": e.code, "why": (e.details or {}).get("messages") or e.message})
    t0 = time.perf_counter()
    t = impl.train(PRODUCT)
    secs = time.perf_counter() - t0
    row = impl.model_row(t.model_version)
    m = store.load(row.path)
    d = WORK / row.path
    doc = {"model_version": t.model_version, "product_id": PRODUCT, "trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "train_seconds_incl_heldout": round(secs, 1), "settings": m.bank.settings.as_dict(),
           "capture": CAPTURE, "roi": _roi(), "training_images": added, "refused_by_gate": refused,
           "memory_bank": {"rows": int(m.bank.memory.shape[0]), "dims": int(m.bank.memory.shape[1]),
                           "grid": list(m.bank.grid), "patches_before_coreset": int(m.features.shape[0] * m.features.shape[1])},
           "files": {f.name: f.stat().st_size for f in sorted(d.iterdir())},
           "model_dir": row.path.replace("\\", "/") + " (under data/patchcore_cups/, gitignored)",
           "c051_thresholds": t.model_dump(mode="json"),
           "heldout_scores": [round(float(x), 6) for x in __import__("backend.app.services.vision.calibration",
                                                                       fromlist=["x"]).heldout_scores(m.features, m.bank, list(m.glare))]}
    (OUT / "model.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(f"model {t.model_version}: {len(added)} samples, {len(refused)} refused, "
          f"bank {m.bank.memory.shape}, {secs:.1f} s; C-051 PASS<={t.threshold_pass} UNSURE<={t.threshold_unsure}")
    _ = np


# ---- calibrate -----------------------------------------------------------------------------------

def _score_split(split: str, skip: set[str], tags: dict) -> list[dict]:
    from backend.app.core.errors import DomainError
    from backend.app.services.vision import impl

    rows = []
    for p in _files(split):
        if p.name in skip:
            continue
        tg = tags.get((split, p.name), {})
        r = {"split": split, "file": p.name, "label": "defect" if "defect" in split else "good",
             "background": tg.get("background", ""), "pose": tg.get("pose", ""), "exposure": tg.get("exposure", "")}
        t0 = time.perf_counter()
        try:
            det = impl.detect([p.read_bytes()], PRODUCT)
        except DomainError as e:
            raise SystemExit(f"{split}/{p.name}: {e.code} {e.message}")
        r["ms"] = round(1000 * (time.perf_counter() - t0), 1)
        r["inspected"] = det.ok
        r["reason"] = det.reason or ""
        r["gate_failed"] = ",".join(k for k, v in det.gate.checks.items() if v == "fail")
        r["score"] = det.score or ""
        r["glare_pct"] = det.glare_masked_pct
        r["heatmap"] = det.anomaly_map_path or ""
        r["model_version"] = det.model_version
        rows.append(r)
    return rows


def _bands(score: float, tp: float, tu: float) -> str:
    return "pass" if score <= tp else "unsure" if score <= tu else "fail"


def _count(good: list[float], bad: list[float], tp: float, tu: float) -> dict:
    gb = [_bands(s, tp, tu) for s in good]
    db = [_bands(s, tp, tu) for s in bad]
    return {"threshold_pass": round(tp, 6), "threshold_unsure": round(tu, 6),
            "escapes": db.count("pass"), "defect_unsure": db.count("unsure"), "defect_fail": db.count("fail"),
            "false_rejects": gb.count("fail"), "good_unsure": gb.count("unsure"), "good_pass": gb.count("pass"),
            "unsure_total": gb.count("unsure") + db.count("unsure"), "n_good": len(good), "n_defect": len(bad)}


def _zero_escape(good: list[float], bad: list[float]) -> tuple[float, float]:
    """PASS just below the lowest defect; UNSURE up to the highest good (no good is FAIL)."""
    allv = sorted(good + bad)
    lo_d = min(bad)
    below = [v for v in allv if v < lo_d]
    tp = (max(below) + lo_d) / 2 if below else lo_d * 0.999
    hi_g = max(good)
    above = [v for v in allv if v > hi_g]
    tu = (hi_g + min(above)) / 2 if above else hi_g * 1.001
    return tp, max(tu, tp + 1e-6)


def _good_pct(good: list[float], _bad: list[float], q: float = 0.95) -> tuple[float, float]:
    """PASS at the q nearest-rank percentile of good scores; UNSURE up to the highest good.
    Uses good images only, so its escape count on the defect images is not fitted."""
    s = sorted(good)
    k = max(1, -(-int(round(q * 1000)) * len(s) // 1000))  # ceil(q n)
    tp = s[k - 1]
    allv = sorted(good + _bad)
    above = [v for v in allv if v > s[-1]]
    tu = (s[-1] + min(above)) / 2 if above else s[-1] * 1.001
    return tp, max(tu, tp + 1e-6)


def _loo(fit, good: list[float], bad: list[float]) -> dict:
    """Leave-one-image-out: refit without the image, then band that image."""
    esc = fr = unsure_d = unsure_g = 0
    for i, s in enumerate(bad):
        tp, tu = fit(good, bad[:i] + bad[i + 1:])
        b = _bands(s, tp, tu)
        esc += b == "pass"
        unsure_d += b == "unsure"
    for j, s in enumerate(good):
        tp, tu = fit(good[:j] + good[j + 1:], bad)
        b = _bands(s, tp, tu)
        fr += b == "fail"
        unsure_g += b == "unsure"
    return {"escapes": esc, "false_rejects": fr, "defect_unsure": unsure_d, "good_unsure": unsure_g,
            "n_good": len(good), "n_defect": len(bad)}


def _svg_strip(groups: list[tuple[str, list[float], str]], lines: list[tuple[float, str, str]], title: str) -> str:
    vals = [v for _, g, _ in groups for v in g] + [v for v, _, _ in lines]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.05 or 1.0
    lo, hi = lo - pad, hi + pad
    W, row, left = 760, 34, 230
    H = 50 + row * len(groups) + 40

    def x(v):
        return left + (v - lo) / (hi - lo) * (W - left - 20)

    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="sans-serif" font-size="12">',
         f'<rect width="{W}" height="{H}" fill="white"/><text x="10" y="20" font-size="14" font-weight="bold">{title}</text>']
    for v, name, colour in lines:
        o.append(f'<line x1="{x(v):.1f}" y1="30" x2="{x(v):.1f}" y2="{H - 30}" stroke="{colour}" stroke-dasharray="4 3"/>'
                 f'<text x="{x(v) + 3:.1f}" y="{H - 16}" fill="{colour}">{name} {v:.3f}</text>')
    for i, (name, g, colour) in enumerate(groups):
        y = 50 + i * row
        o.append(f'<text x="10" y="{y + 4}">{name} (n={len(g)})</text>')
        for k, v in enumerate(sorted(g)):
            o.append(f'<circle cx="{x(v):.1f}" cy="{y + (k % 3 - 1) * 5}" r="4" fill="{colour}" fill-opacity="0.6"/>')
    for t in range(6):
        v = lo + (hi - lo) * t / 5
        o.append(f'<text x="{x(v) - 12:.1f}" y="{H - 2}" fill="#666">{v:.2f}</text>')
    o.append("</svg>")
    return "\n".join(o)


HEAT_LO, HEAT_HI = 1.5, 4.0  # fixed colour scale of the heatmap sheets (score units)
BORDER_FRAC = 0.12  # a peak this close to the crop's edge is on the background, not the cup


def _maps(files: list[Path]):
    """The app's own scoring steps (prepare -> extract -> anomaly_maps) for the current model,
    returning (crop, map, glare mask, peak (x, y)) per file. Used for the sheets only."""
    import numpy as np

    from backend.app.services.capture import config as capture_config
    from backend.app.services.vision import impl, store
    from backend.app.services.vision.patchcore import anomaly_maps, extract

    row = impl._current_row(PRODUCT)
    m = store.load(row.path)
    pc = impl._with_model_prep(capture_config.load(PRODUCT), m.bank.settings)
    out = []
    for f in files:
        prep = impl.prepare(f.read_bytes(), pc, m.template)
        feats, grid = extract([prep.x], m.bank.settings)
        amap = anomaly_maps(feats, m.bank.memory, grid, m.bank.settings.input_size)[0]
        masked = np.where(prep.glare, -np.inf, amap)
        y, x = np.unravel_index(int(np.argmax(masked)), amap.shape)
        out.append(((prep.x[..., ::-1] * 255).astype(np.uint8), amap, prep.glare, (int(x), int(y))))
    return out


def _heat_sheet(rows: list[dict], name: str) -> dict:
    """Crop | heatmap overlay with the peak marked. Returns how many peaks sit near the crop's
    edge (background) per label."""
    import cv2
    import numpy as np

    rows = sorted(rows, key=lambda r: (r["label"], float(r["score"] or 0)))
    maps = _maps([_dir(r["split"]) / r["file"] for r in rows])
    tiles, edge = [], {}
    for r, (crop, amap, _, (px, py)) in zip(rows, maps):
        s = crop.shape[0]
        b = BORDER_FRAC * s
        at_edge = px < b or py < b or px > s - b or py > s - b
        r["peak_at_crop_edge"] = at_edge
        edge.setdefault(r["label"], [0, 0])
        edge[r["label"]][0] += at_edge
        edge[r["label"]][1] += 1
        norm = np.clip((amap - HEAT_LO) / (HEAT_HI - HEAT_LO) * 255, 0, 255).astype(np.uint8)
        heat = cv2.applyColorMap(norm, cv2.COLORMAP_JET)
        over = cv2.addWeighted(crop, 0.5, heat, 0.5, 0)
        cv2.circle(over, (px, py), 9, (255, 255, 255), 2)
        t = cv2.copyMakeBorder(cv2.hconcat([crop, over]), 0, 22, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        colour = (0, 120, 0) if r["label"] == "good" else (0, 0, 200)
        cv2.putText(t, f"{r['label'][0].upper()} {float(r['score']):.3f} {r['background']}/{r['pose']}"
                       f"{' EDGE' if at_edge else ''}", (4, 240), cv2.FONT_HERSHEY_SIMPLEX, 0.45, colour, 1)
        tiles.append(t)
    cv2.imwrite(str(OUT / name), _sheet(tiles, 5), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return {k: {"peak_at_crop_edge": v[0], "of": v[1]} for k, v in edge.items()}


def cmd_calibrate(_: argparse.Namespace) -> None:
    import numpy as np

    _env()
    from backend.app.services.vision import impl

    model = json.loads((OUT / "model.json").read_text(encoding="utf-8"))
    cur = impl.current_model(PRODUCT)
    if cur["model_version"] != model["model_version"]:
        raise SystemExit(f"the data folder's model {cur['model_version']} is not {model['model_version']}: run train")
    tags = _tags()
    skip = leaked("calib_good")
    rows = _score_split("calib_good", set(skip), tags) + _score_split("calib_defect", set(leaked("calib_defect")), tags)
    with (OUT / "calibration_scores.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    ins = [r for r in rows if r["inspected"]]
    good = [float(r["score"]) for r in ins if r["label"] == "good"]
    bad = [float(r["score"]) for r in ins if r["label"] == "defect"]
    ev = _evalmod()

    def st(v):
        if not v:
            return None
        a = np.asarray(v)
        return {"n": len(v), "min": round(float(a.min()), 4), "p25": round(float(np.percentile(a, 25)), 4),
                "median": round(float(np.median(a)), 4), "p75": round(float(np.percentile(a, 75)), 4),
                "max": round(float(a.max()), 4)}

    by = {}
    for key in ("background", "pose", "exposure"):
        for lab in ("good", "defect"):
            for val in sorted({r[key] for r in ins}):
                v = [float(r["score"]) for r in ins if r["label"] == lab and r[key] == val]
                if v:
                    by[f"{lab} / {key}={val}"] = st(v)
    within = {}
    for key in ("background", "pose"):
        for val in sorted({r[key] for r in ins}):
            g = [float(r["score"]) for r in ins if r["label"] == "good" and r[key] == val]
            d = [float(r["score"]) for r in ins if r["label"] == "defect" and r[key] == val]
            within[f"{key}={val}"] = {"auroc": ev.auroc(g, d), "n_good": len(g), "n_defect": len(d)}
    c051 = model["c051_thresholds"]
    tp51, tu51 = float(c051["threshold_pass"]), float(c051["threshold_unsure"])
    methods = {
        "A_c051_good_only_setup": {"how": "existing rule (C-051): setup held-out max + margin; UNSURE band above it. "
                                          "Uses no calibration image, so these counts are not fitted.",
                                   **_count(good, bad, tp51, tu51), "loo": None},
        "B_zero_escape_fit": {"how": "OPTIMISTIC: PASS just below the lowest calibration defect, UNSURE up to the highest "
                                     "calibration good. Fitted on the same defect images it is counted on.",
                              **_count(good, bad, *_zero_escape(good, bad)), "loo": _loo(_zero_escape, good, bad)},
        "C_good_p95": {"how": "PASS at the 95th percentile (nearest rank) of calibration good scores, UNSURE up to the "
                              "highest good. Fitted on good images only, so the escape count is not fitted.",
                       **_count(good, bad, *_good_pct(good, bad)), "loo": _loo(_good_pct, good, bad)},
    }
    for m in methods.values():
        if m["loo"]:
            m["loo"]["escape_rate"] = ev.rate(m["loo"]["escapes"], m["loo"]["n_defect"])
            m["loo"]["false_reject_rate"] = ev.rate(m["loo"]["false_rejects"], m["loo"]["n_good"])
    doc = {"model_version": model["model_version"], "calibrated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "excluded_calib_good": skip, "not_inspected": [{"file": r["file"], "label": r["label"], "reason": r["reason"],
                                                          "gate_failed": r["gate_failed"]} for r in rows if not r["inspected"]],
           "good": st(good), "defect": st(bad), "auroc_all": ev.auroc(good, bad), "by_condition": by,
           "auroc_within_condition": within, "methods": methods,
           "mean_ms": round(float(np.mean([r["ms"] for r in rows])), 1)}
    (OUT / "calibration.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    lines = [(tp51, "A pass", "#888"), (methods["B_zero_escape_fit"]["threshold_pass"], "B pass", "#c00"),
             (methods["C_good_p95"]["threshold_pass"], "C pass", "#06c")]
    groups = [("good, all", good, "#2a7"), ("defect, all", bad, "#c33")]
    for key in ("background", "pose"):
        for val in sorted({r[key] for r in ins}):
            g = [float(r["score"]) for r in ins if r["label"] == "good" and r[key] == val]
            d = [float(r["score"]) for r in ins if r["label"] == "defect" and r[key] == val]
            if g:
                groups.append((f"good, {val}", g, "#2a7"))
            if d:
                groups.append((f"defect, {val}", d, "#c33"))
    (OUT / "calibration_scores.svg").write_text(
        _svg_strip(groups, lines, f"Calibration scores, model {model['model_version']}"), encoding="utf-8")
    doc["peaks"] = _heat_sheet(ins, "heatmaps_calibration.jpg")
    (OUT / "calibration.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    print(json.dumps({k: doc[k] for k in ("good", "defect", "auroc_all", "auroc_within_condition", "not_inspected", "peaks")}, indent=1))
    for k, m in methods.items():
        print(k, {x: m[x] for x in ("threshold_pass", "threshold_unsure", "escapes", "false_rejects", "unsure_total")},
              "LOO:", m["loo"] and {x: m["loo"][x] for x in ("escapes", "false_rejects", "defect_unsure", "good_unsure")})


# ---- freeze --------------------------------------------------------------------------------------

FROZEN_LABEL = "provisional, development only, fitted on the calibration defects"
METHODS = {"B": ("B_zero_escape_fit", "labelled_zero_escape")}


def load_frozen():
    """The frozen thresholds file -> Thresholds. SystemExit when missing."""
    from backend.app.schemas.detection import Thresholds

    f = OUT / "thresholds.json"
    if not f.exists():
        raise SystemExit(f"{f} is missing: run `freeze` first")
    doc = json.loads(f.read_text(encoding="utf-8"))
    t = Thresholds.model_validate(doc["thresholds"])
    if doc.get("method") != METHOD_B or t.method != "labelled_zero_escape":
        raise SystemExit(f"{f} is not the frozen method-B file")
    return t, doc


def require_method_b(cur: dict, t) -> None:
    """The test (and the dry run) run only with the frozen method-B thresholds active."""
    if (cur["model_version"], cur["threshold_pass"], cur["threshold_unsure"]) != \
            (t.model_version, t.threshold_pass, t.threshold_unsure):
        raise SystemExit(f"active model/thresholds {cur} are not the frozen method B "
                         f"(PASS <= {t.threshold_pass}, UNSURE <= {t.threshold_unsure}): refusing to run")


# ---- B2: stricter PASS limit for demo batches (post-hoc; the reported test stays method B) ------

METHOD_B = "B_zero_escape_fit"
B2_FILE = OUT / "thresholds_b2.json"
B2_PASS = "2.700000"
B2_METHOD = "labelled_post_hoc_b2"
B2_LABEL = "B2: stricter, post-hoc (chosen after the development test), not independently measured"
B2_POST_HOC = ("post-hoc, chosen after seeing development test and dry-run results; "
               "not an independent measurement")
B2_SCOPE = "supersedes B for new demo batches only; reported test results remain method B"
B2_SETS = {"calibration": "calibration_scores.csv", "test": "test_results.csv",
           "dry_run": "demo_dryrun/results.csv"}


def make_b2(b, threshold_pass: str = B2_PASS):
    """B2 from method B: ONLY the PASS limit moves down; UNSURE stays B's, so B2 can never turn
    a PASS or UNSURE into FAIL. Same model, same everything else."""
    from decimal import Decimal

    from backend.app.schemas.common import fmt6, utc_now_ms
    from backend.app.schemas.detection import Thresholds

    if not Decimal(0) < Decimal(threshold_pass) < Decimal(b.threshold_pass):
        raise SystemExit(f"B2 PASS {threshold_pass} must be above 0 and below method B's {b.threshold_pass}")
    d = b.model_dump()
    d.update(threshold_pass=fmt6(threshold_pass), band=fmt6(Decimal(b.threshold_unsure) - Decimal(threshold_pass)),
             method=B2_METHOD, warning=B2_LABEL, computed_at=utc_now_ms())
    return Thresholds.model_validate(d)


def load_b2():
    """thresholds_b2.json -> Thresholds, checked against the frozen method-B file."""
    from backend.app.schemas.detection import Thresholds

    if not B2_FILE.exists():
        raise SystemExit(f"{B2_FILE} is missing: run `freeze-b2` first")
    t = Thresholds.model_validate(json.loads(B2_FILE.read_text(encoding="utf-8"))["thresholds"])
    b, _ = load_frozen()
    if (t.model_version, t.threshold_unsure, t.method) != (b.model_version, b.threshold_unsure, B2_METHOD) \
            or not float(t.threshold_pass) < float(b.threshold_pass):
        raise SystemExit(f"{B2_FILE} does not match method B (same model, same UNSURE limit, lower PASS)")
    return t


def b2_costs(tp: float, tu: float) -> dict:
    """Bands on the STORED scores (nothing is scored again) of each set, at the given limits."""
    out = {}
    for name, rel in B2_SETS.items():
        with (OUT / rel).open(encoding="utf-8") as f:
            rows = [r for r in csv.DictReader(f) if r["inspected"] == "True" and r["score"]]
        bands = [(r["label"], _bands(float(r["score"]), tp, tu)) for r in rows]
        crushed = [float(r["score"]) for r in rows if r["label"] == "defect"]
        out[name] = {"inspected": len(rows),
                     "unsure": sum(b == "unsure" for _, b in bands),
                     "fail": sum(b == "fail" for _, b in bands),
                     "escapes": sum(lab == "defect" and b == "pass" for lab, b in bands),
                     "false_rejects": sum(lab == "good" and b == "fail" for lab, b in bands),
                     "lowest_crushed_score": f"{min(crushed):.6f}" if crushed else None}
    return out


def cmd_freeze_b2(_: argparse.Namespace) -> None:
    if B2_FILE.exists():
        raise SystemExit(f"{B2_FILE} exists: B2 is fixed; delete nothing, use apply-b2 / restore-b")
    b, _ = load_frozen()
    t = make_b2(b)
    tp, tu, bp = float(t.threshold_pass), float(t.threshold_unsure), float(b.threshold_pass)
    after, before = b2_costs(tp, tu), b2_costs(bp, tu)
    lowest = min(float(v["lowest_crushed_score"]) for v in after.values() if v["lowest_crushed_score"])
    if any(after[k]["fail"] != before[k]["fail"] for k in after):
        raise SystemExit("B2 changed a FAIL count: it must only move PASS -> UNSURE")
    doc = {
        "label": B2_LABEL,
        "post_hoc": B2_POST_HOC,
        "scope": B2_SCOPE,
        "date": t.computed_at[:10],
        "method": B2_METHOD,
        "how": (f"PASS limit set below every crushed-cup score seen in calibration, test and dry run "
                f"(lowest {lowest:.3f}); chosen after seeing those results. UNSURE limit unchanged from "
                f"method B ({t.threshold_unsure}), so FAIL counts and false rejects are unchanged; more "
                "borderline items go to a person."),
        "says_nothing_about_new_cups": "It says nothing about new cups: a milder dent scoring below "
                                       f"{t.threshold_pass[:4]} would still pass.",
        "official_results": "The official development-test results remain method B "
                            "(eval/patchcore/thresholds.json, test_report.md).",
        "thresholds": json.loads(t.model_dump_json()),
        "method_b": {"threshold_pass": b.threshold_pass, "threshold_unsure": b.threshold_unsure,
                     "file": "eval/patchcore/thresholds.json"},
        "stored_scores_b2": after,
        "stored_scores_method_b": before,
        "score_files_sha256": {k: hashlib.sha256((OUT / v).read_bytes()).hexdigest() for k, v in B2_SETS.items()},
    }
    B2_FILE.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(doc, indent=2))


def app_product_id(unit: str) -> str:
    """The installed paper-cup product in the app database (scripts/patchcore_cups.py install)."""
    from sqlalchemy import select

    from backend.app.db.models_core import Product
    from backend.app.db.session import SessionLocal

    with SessionLocal() as s:
        ids = list(s.scalars(select(Product.product_id).where(Product.unit_id == unit,
                                                              Product.name == PRODUCT_NAME)))
    if len(ids) != 1:
        raise SystemExit(f"expected one '{PRODUCT_NAME}' product in unit {unit}, found {ids}: run `install` first")
    return ids[0]


def switch_thresholds(pid: str, t) -> dict:
    """Make t the product's active thresholds (C-067 apply_thresholds) for NEW batches; open and
    signed batches keep the thresholds they pinned. NO_MODEL unless t is for the current model."""
    from backend.app.core.errors import DomainError
    from backend.app.services.vision import impl

    cur = impl.current_model(pid)  # NO_MODEL when there is none
    if cur["model_version"] != t.model_version:
        raise DomainError("NO_MODEL", f"thresholds are for model {t.model_version}, but {pid} uses "
                                      f"{cur['model_version']}", {"model_version": cur["model_version"]})
    return impl.apply_thresholds(pid, t.model_copy(update={"product_id": pid}))


def _switch_cmd(args: argparse.Namespace, t, what: str) -> None:
    from backend.app.config import get_settings
    from backend.app.core.errors import DomainError

    print(f"app database: {get_settings().DATABASE_URL}")
    pid = app_product_id(args.unit)
    try:
        out = switch_thresholds(pid, t)
    except DomainError as e:  # NO_MODEL: nothing was changed
        raise SystemExit(f"{e.code.value}: {e.message}; nothing was changed") from None
    print(f"{pid}: {what} active for NEW batches: PASS <= {out['threshold_pass']}, "
          f"UNSURE <= {out['threshold_unsure']} ({out['method']}). Existing batches keep what they pinned.")


def cmd_apply_b2(args: argparse.Namespace) -> None:
    _switch_cmd(args, load_b2(), "B2")


def cmd_restore_b(args: argparse.Namespace) -> None:
    _switch_cmd(args, load_frozen()[0], "method B")


def cmd_freeze(args: argparse.Namespace) -> None:
    out = OUT / "thresholds.json"
    if out.exists():
        raise SystemExit(f"{out} exists: the thresholds are frozen; no more tuning")
    _env()
    import numpy as np

    from backend.app.schemas.common import utc_now_ms
    from backend.app.schemas.detection import Thresholds
    from backend.app.services.vision import impl

    key, method = METHODS[args.method]
    cal = json.loads((OUT / "calibration.json").read_text(encoding="utf-8"))
    model = json.loads((OUT / "model.json").read_text(encoding="utf-8"))
    if impl.current_model(PRODUCT)["model_version"] != cal["model_version"] or model["model_version"] != cal["model_version"]:
        raise SystemExit("the installed model is not the calibrated one: run train, then calibrate")
    m = cal["methods"][key]
    with (OUT / "calibration_scores.csv").open(encoding="utf-8") as f:
        good = [float(r["score"]) for r in csv.DictReader(f) if r["label"] == "good" and r["inspected"] == "True"]
    tp, tu = f"{m['threshold_pass']:.6f}", f"{m['threshold_unsure']:.6f}"
    t = Thresholds(product_id=PRODUCT, model_version=cal["model_version"], threshold_pass=tp, threshold_unsure=tu,
                   status="provisional", n_samples=len(good), heldout_max=f"{max(good):.6f}",
                   heldout_median=f"{float(np.median(good)):.6f}", margin="0.000000",
                   band=f"{float(tu) - float(tp):.6f}", computed_at=utc_now_ms(), warning=FROZEN_LABEL,
                   method=method, n_defect=m["n_defect"])
    doc = {"label": FROZEN_LABEL, "method": key, "how": m["how"], "thresholds": t.model_dump(mode="json"),
           "calibration_counts": {k: m[k] for k in ("escapes", "defect_unsure", "defect_fail", "false_rejects",
                                                    "good_unsure", "good_pass", "n_good", "n_defect")},
           "leave_one_out": {k: m["loo"][k] for k in ("escapes", "false_rejects", "defect_unsure", "good_unsure",
                                                      "n_good", "n_defect")},
           "calibration_scores_sha256": _sha(OUT / "calibration_scores.csv"),
           "note": "heldout_max / heldout_median / n_samples describe the good calibration photos; margin is 0 "
                   "because PASS is set below the highest good score (method B); band = UNSURE - PASS."}
    impl.apply_thresholds(PRODUCT, t)
    out.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    row = impl.model_row(t.model_version)
    (OUT / "model_meta.json").write_text((WORK / row.path / "meta.json").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"frozen {key} for {t.model_version}: PASS <= {tp}, UNSURE <= {tu} ({FROZEN_LABEL})")


# ---- test (once) ---------------------------------------------------------------------------------

def _rates(tp: int, fn: int, fp: int, tn: int) -> dict:
    def div(a, b):
        return round(a / b, 4) if b else None

    prec, rec = div(tp, tp + fp), div(tp, tp + fn)
    return {"tp": tp, "fn": fn, "fp": fp, "tn": tn, "accuracy": div(tp + tn, tp + fn + fp + tn),
            "precision": prec, "recall_defect_detection_rate": rec,
            "f1": round(2 * prec * rec / (prec + rec), 4) if prec and rec else None,
            "specificity": div(tn, tn + fp), "false_acceptance_rate": div(fn, tp + fn),
            "false_rejection_rate": div(fp, fp + tn)}


def _average_precision(good: list[float], bad: list[float]) -> float | None:
    if not good or not bad:
        return None
    pts = sorted([(s, 1) for s in bad] + [(s, 0) for s in good], key=lambda x: -x[0])
    tp = fp = 0
    ap = 0.0
    for s, y in pts:
        if y:
            tp += 1
            ap += tp / (tp + fp)
        else:
            fp += 1
    return round(ap / len(bad), 4)


def cmd_test(args: argparse.Namespace) -> None:
    _env()
    import numpy as np

    from backend.app.services.vision import impl

    t, frozen = load_frozen()
    require_method_b(impl.current_model(PRODUCT), t)  # never B2 or anything else
    log = OUT / "test_runs.jsonl"
    runs = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    if runs and not args.again:
        raise SystemExit(f"the test split was already scored ({len(runs)} run(s) in {log}); report run 1")
    excl = json.loads((OUT / "test_exclusions.json").read_text(encoding="utf-8"))
    skip = {(e["split"], e["file"]) for e in excl["excluded"]}
    tags = _tags()
    rows = []
    for split in ("test_good", "test_defect"):
        rows += _score_split(split, {f for s, f in skip if s == split}, tags)
    tp_, tu_ = float(t.threshold_pass), float(t.threshold_unsure)
    for r in rows:
        r["band"] = _bands(float(r["score"]), tp_, tu_) if r["inspected"] else "not_inspected"
        r["human_review"] = r["band"] in ("unsure", "fail")
        r["correct"] = (r["band"] == "pass") if r["label"] == "good" else (r["band"] == "fail")
    run_no = len(runs) + 1
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"run": run_no, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "model_version": t.model_version, "threshold_pass": t.threshold_pass,
                            "threshold_unsure": t.threshold_unsure, "images": len(rows),
                            "excluded": sorted(f for _, f in skip)}) + "\n")
    with (OUT / "test_results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    ins = [r for r in rows if r["inspected"]]
    good = [float(r["score"]) for r in ins if r["label"] == "good"]
    bad = [float(r["score"]) for r in ins if r["label"] == "defect"]

    def bands(lab, rs=ins):
        b = [r["band"] for r in rs if r["label"] == lab]
        return {k: b.count(k) for k in ("pass", "unsure", "fail")}

    g, d = bands("good"), bands("defect")
    # positive = defect. UNSURE as caught: unsure+fail flagged. UNSURE as missed: only fail flagged.
    caught = _rates(d["unsure"] + d["fail"], d["pass"], g["unsure"] + g["fail"], g["pass"])
    missed = _rates(d["fail"], d["pass"] + d["unsure"], g["fail"], g["pass"] + g["unsure"])
    split_by = {}
    for key in ("background", "pose", "exposure"):
        for val in sorted({r[key] for r in ins}):
            sub = [r for r in ins if r[key] == val]
            split_by[f"{key}={val}"] = {"good": bands("good", sub), "defect": bands("defect", sub)}
    ev = _evalmod()
    res = {"title": TEST_TITLE,
           "run": run_no, "model_version": t.model_version, "thresholds": {"pass": t.threshold_pass, "unsure": t.threshold_unsure,
                                                                            "label": frozen["label"]},
           "excluded": excl["excluded"], "n": {"good": len([r for r in rows if r["label"] == "good"]),
                                               "defect": len([r for r in rows if r["label"] == "defect"])},
           "not_inspected": [{"file": r["file"], "label": r["label"], "gate_failed": r["gate_failed"]} for r in rows if not r["inspected"]],
           "bands": {"good": g, "defect": d}, "binary_unsure_as_caught": caught, "binary_unsure_as_missed": missed,
           "roc_auc": ev.auroc(good, bad), "pr_auc_average_precision": _average_precision(good, bad),
           "escape_rate_ci95": ev.rate(d["pass"], len(bad)), "false_reject_rate_ci95": ev.rate(g["fail"], len(good)),
           "by_condition": split_by, "median_ms": float(np.median([r["ms"] for r in rows])),
           "mean_ms": round(float(np.mean([r["ms"] for r in rows])), 1),
           "scores": {"good": sorted(round(x, 4) for x in good), "defect": sorted(round(x, 4) for x in bad)}}
    flagged = [r for r in ins if (r["label"] == "defect" and r["band"] == "pass") or
               (r["label"] == "good" and r["band"] == "fail") or r["band"] == "unsure"]
    if flagged:
        res["peaks_flagged"] = _heat_sheet(flagged, "heatmaps_test_errors_unsure.jpg")
    res["peaks_all"] = _heat_sheet(list(ins), "heatmaps_test_all.jpg")
    (OUT / "test_results.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    groups = [("good, all", good, "#2a7"), ("defect, all", bad, "#c33")]
    for key in ("background", "pose"):
        for val in sorted({r[key] for r in ins}):
            for lab, col in (("good", "#2a7"), ("defect", "#c33")):
                v = [float(r["score"]) for r in ins if r["label"] == lab and r[key] == val]
                if v:
                    groups.append((f"{lab}, {val}", v, col))
    (OUT / "test_scores.svg").write_text(_svg_strip(groups, [(tp_, "PASS", "#c00"), (tu_, "UNSURE", "#06c")],
                                                    f"Test scores (run {run_no}), model {t.model_version}"), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("run", "n", "not_inspected", "bands", "binary_unsure_as_caught",
                                         "binary_unsure_as_missed", "roc_auc", "pr_auc_average_precision",
                                         "by_condition", "median_ms")}, indent=1))


# ---- install into the app ------------------------------------------------------------------------

PRODUCT_NAME = "Paper cup (black ripple wall)"
RULE_SOURCE = ("Inspect Chain demo rule (unit, not a buyer specification): a deformed cup (heavy crush) "
               "is rejected. Detector thresholds are provisional, development only, fitted on the "
               "calibration defects (eval/patchcore/thresholds.json).")


def install_product(c, headers: dict, log=print) -> str:
    """Install the paper-cup product in the signed-in owner's unit through the app's own API:
    product, inspection region (whole frame, locked), capture settings, the setup_good photos as
    good samples, the model (must rebuild to the FROZEN model_version, else nothing is activated),
    the frozen thresholds, and an active rule set "deformed -> reject". Idempotent. Returns the
    product_id. `c` is a FastAPI TestClient (or anything with .get/.post/.put like it)."""
    from backend.app.core.errors import DomainError
    from backend.app.services.vision import impl

    t, _ = load_frozen()

    def ok(r, what):
        if r.status_code >= 300:
            raise SystemExit(f"{what}: HTTP {r.status_code} {r.text[:300]}")
        return r.json()

    prods = [p for p in ok(c.get("/products", headers=headers), "list products") if p["name"] == PRODUCT_NAME]
    if prods:
        pid = prods[0]["product_id"]
        log(f"product {pid} exists")
    else:
        pid = ok(c.post("/products", json={"name": PRODUCT_NAME}, headers=headers), "create product")["product_id"]
        log(f"created product {pid}")
    prod = ok(c.get(f"/products/{pid}", headers=headers), "read product")
    if not prod.get("roi_locked"):
        ok(c.put(f"/products/{pid}/roi", json=_roi(), headers=headers), "set ROI")
        ok(c.post(f"/products/{pid}/roi/lock", headers=headers), "lock ROI")
        log(f"inspection region set to the whole {_roi()['w']}x{_roi()['h']} frame and locked")
    ok(c.put(f"/products/{pid}/capture-config", json={"capture_config": CAPTURE}, headers=headers), "capture settings")
    have = ok(c.get(f"/products/{pid}/samples", headers=headers), "list samples")
    if not have:
        for f in _files("setup_good"):
            ok(c.post(f"/products/{pid}/samples", files={"image": (f.name, f.read_bytes(), "image/jpeg")},
                      headers=headers), f"sample {f.name}")
        log(f"added {len(_files('setup_good'))} good samples from {_dir('setup_good')}")
    try:
        cur = impl.current_model(pid)
    except DomainError:
        cur = None
    if cur and (cur["model_version"], cur["threshold_pass"], cur["threshold_unsure"]) == \
            (t.model_version, t.threshold_pass, t.threshold_unsure):
        log(f"model {t.model_version} with the frozen thresholds is already current")
    elif SET == "photos" and cur and (cur["model_version"], cur["threshold_pass"], cur["threshold_unsure"]) == \
            (t.model_version, B2_PASS, t.threshold_unsure):
        log(f"model {t.model_version} is current with the B2 thresholds; left as is (restore-b switches back)")
    else:
        built = impl.train(pid, make_current=False)  # a candidate: not used by any batch yet
        if built.model_version != t.model_version:
            raise SystemExit(f"NO_MODEL: rebuilt model {built.model_version} is not the frozen "
                             f"{t.model_version}; nothing was activated")
        impl.apply_thresholds(pid, t.model_copy(update={"product_id": pid}))
        impl.activate_model(pid, t.model_version)
        log(f"model {t.model_version} rebuilt (same version), frozen thresholds applied, made current")
    sets = ok(c.get(f"/products/{pid}/rule-sets", headers=headers), "list rule sets")
    if not any(r["status"] == "active" for r in sets):
        rs = ok(c.post(f"/products/{pid}/rule-sets", headers=headers, json={
            "provenance": "unit", "source_text": RULE_SOURCE,
            "rules": [{"defect_type": "deformed", "action": "reject", "source": "owner_confirmed"}]}), "rule set")
        ok(c.post(f"/rule-sets/{rs['rule_set_id']}/rules/deformed/confirm", headers=headers), "confirm rule")
        ok(c.post(f"/rule-sets/{rs['rule_set_id']}/activate", headers=headers), "activate rule set")
        log(f"rule set {rs['rule_set_id']} (deformed -> reject) confirmed and active")
    return pid


def cmd_install(args: argparse.Namespace) -> None:
    """Into the app's own database (DATA_DIR from .env), for unit --unit."""
    for flag in ("USE_STUBS_VISION", "USE_STUBS_RULES", "USE_STUBS_TRUST"):
        os.environ[flag] = "false"
    from fastapi.testclient import TestClient

    from backend.app.config import get_settings
    from backend.app.main import app

    print(f"app database: {get_settings().DATABASE_URL}")
    with TestClient(app) as c:
        r = c.post("/auth/login", json={"unit_id": args.unit, "name": args.owner, "secret": args.password})
        if r.status_code != 200 or "access_token" not in r.json():
            raise SystemExit(f"owner login for {args.unit} failed ({r.status_code}): run `python scripts/seed_demo.py` first")
        pid = install_product(c, {"Authorization": f"Bearer {r.json()['access_token']}"})
    print(f"done: product {pid} in unit {args.unit}. Open a batch for it in the owner console.")


# ---- demo dry run (not part of the test) ---------------------------------------------------------

def cmd_dryrun(_: argparse.Namespace) -> None:
    _env()
    from backend.app.services.vision import impl

    t, frozen = load_frozen()
    require_method_b(impl.current_model(PRODUCT), t)
    out = OUT / "demo_dryrun"
    out.mkdir(parents=True, exist_ok=True)
    root = DATASET / "demo_dryrun"
    groups = sorted(d.name for d in root.iterdir() if d.is_dir()) if root.is_dir() else []
    if not groups and not (root.is_dir() and any(f.is_file() for f in root.iterdir())):
        raise SystemExit(f"no photos in {root}")
    rows = []
    for g in groups or [""]:  # one level of sub-folders (good/, defect/, side/), or the photos directly
        split = f"demo_dryrun/{g}" if g else "demo_dryrun"
        for r in _score_split(split, set(), {}):
            r["group"] = g or "-"
            rows.append(r)
    for r in rows:
        r["label"] = r["group"]  # the folder name, for the sheet; not used to judge anything
        r["band"] = _bands(float(r["score"]), float(t.threshold_pass), float(t.threshold_unsure)) if r["inspected"] else "not_inspected"
    with (out / "results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    ins = [r for r in rows if r["inspected"]]
    if ins:
        _heat_sheet(ins, "demo_dryrun/heatmaps.jpg")
    order = {"good": 0, "side": 1, "defect": 2}
    rows.sort(key=lambda r: (order.get(r["group"], 9), float(r["score"] or 0)))
    L = ["# Demo dry run (not part of the test, used for nothing else)", "",
         f"Frozen model `{t.model_version}`, PASS <= {t.threshold_pass}, UNSURE <= {t.threshold_unsure} "
         f"({frozen['label']}). Photos: `dataset/demo_dryrun/`. Heatmaps: `heatmaps.jpg` (same order as below, "
         "grouped by folder, sorted by score). No record was created: scored with the vision service only.",
         "", "| Folder | File | Verdict | Score | Gate |", "|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['group']} | {r['file']} | {r['band'].upper()} | {r['score'][:8] if r['score'] else '-'} | "
                 f"{r['gate_failed'] or 'ok'} |")
    for g in sorted({r["group"] for r in rows}, key=lambda x: order.get(x, 9)):
        b = [r["band"] for r in rows if r["group"] == g]
        L.append("")
        L.append(f"- {g}: " + ", ".join(f"{k.upper()} {b.count(k)}" for k in ("pass", "unsure", "fail", "not_inspected") if b.count(k)))
    (out / "README.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


# ---- compare (--set live): the live test frames scored with the P-02 model ------------------------

def cmd_compare(args: argparse.Namespace) -> None:
    """Score the live test frames with the P-02 (photos) model, on a COPY of its work folder, so
    P-02's own files are never written. Bands under P-02's method B and B2 files (read only)."""
    import shutil
    import tempfile

    if SET != "live":
        raise SystemExit("compare is for --set live (it scores the live test frames with the P-02 model)")
    b = json.loads((P02_OUT / "thresholds.json").read_text(encoding="utf-8"))["thresholds"]
    b2 = json.loads((P02_OUT / "thresholds_b2.json").read_text(encoding="utf-8"))["thresholds"]
    scratch = Path(args.scratch) if args.scratch else Path(tempfile.mkdtemp(prefix="p02_compare_"))
    work = scratch / "patchcore_cups"
    if work.exists():
        raise SystemExit(f"{work} exists: give an empty --scratch folder")
    shutil.copytree(P02_WORK, work)
    os.environ["DATA_DIR"] = str(work)
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault("VISION_BACKBONE", "resnet18")
    import numpy as np

    from backend.app.services.vision import impl

    cur = impl.current_model(PRODUCT)["model_version"]
    if cur != b["model_version"]:
        raise SystemExit(f"the copied P-02 work folder has model {cur}, not the frozen {b['model_version']}")
    excl = json.loads((OUT / "test_exclusions.json").read_text(encoding="utf-8"))
    skip = {(e["split"], e["file"]) for e in excl["excluded"]}
    rows = []
    for split in ("test_good", "test_defect"):
        rows += _score_split(split, {f for s, f in skip if s == split}, {})
    sets = {"B": b, "B2": b2}
    for r in rows:
        for k, t in sets.items():
            r[f"band_{k}"] = _bands(float(r["score"]), float(t["threshold_pass"]), float(t["threshold_unsure"])) \
                if r["inspected"] else "not_inspected"
    with (OUT / "compare_p02.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    ins = [r for r in rows if r["inspected"]]
    res = {"what": "live test frames scored with the P-02 photos model (copy of data/patchcore_cups)",
           "model_version": cur, "thresholds": {k: {"pass": t["threshold_pass"], "unsure": t["threshold_unsure"],
                                                    "method": t["method"]} for k, t in sets.items()},
           "n": {lab: len([r for r in rows if r["label"] == lab]) for lab in ("good", "defect")},
           "not_inspected": [{"file": r["file"], "label": r["label"], "gate_failed": r["gate_failed"]}
                             for r in rows if not r["inspected"]],
           "bands": {k: {lab: {x: [r[f"band_{k}"] for r in ins if r["label"] == lab].count(x)
                               for x in ("pass", "unsure", "fail")} for lab in ("good", "defect")} for k in sets},
           "median_ms": float(np.median([r["ms"] for r in rows])),
           "scores": {lab: sorted(round(float(r["score"]), 4) for r in ins if r["label"] == lab)
                      for lab in ("good", "defect")}}
    if ins:
        res["peaks"] = _heat_sheet(list(ins), "heatmaps_p02_test.jpg")
    (OUT / "compare_p02.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("model_version", "n", "not_inspected", "bands", "median_ms")}, indent=1))
    print(f"scratch copy (delete when done): {scratch}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", default="photos", choices=("photos", "live"), dest="dataset_set",
                    help="photos: P-02 (default, unchanged); live: the live-rig product P-03")
    sub = ap.add_subparsers(dest="cmd", required=True)
    cp = sub.add_parser("compare", help="--set live: score the live test frames with the P-02 model (scratch copy)")
    cp.add_argument("--scratch", default="", help="empty folder for the copy (default: a new temp folder)")
    cp.set_defaults(fn=cmd_compare)
    sub.add_parser("dedup-test").set_defaults(fn=cmd_dedup_test)
    sub.add_parser("crops").set_defaults(fn=cmd_crops)
    t = sub.add_parser("train")
    t.add_argument("--force", action="store_true", help="delete the work folder (data/patchcore_cups/ or .work/patchcore_live/) and rebuild")
    t.set_defaults(fn=cmd_train)
    sub.add_parser("calibrate").set_defaults(fn=cmd_calibrate)
    f = sub.add_parser("freeze")
    f.add_argument("--method", required=True, choices=sorted(METHODS))
    f.set_defaults(fn=cmd_freeze)
    t2 = sub.add_parser("test")
    t2.add_argument("--again", action="store_true", help="score the test split again (the report must use run 1)")
    t2.set_defaults(fn=cmd_test)
    i = sub.add_parser("install", help="install the cup product + frozen model in the app database")
    i.add_argument("--unit", default="U-01")
    i.add_argument("--owner", default="owner")
    i.add_argument("--password", default="demo-owner-pass")
    i.set_defaults(fn=cmd_install)
    sub.add_parser("dryrun", help="score dataset/demo_dryrun with the frozen model").set_defaults(fn=cmd_dryrun)
    sub.add_parser("freeze-b2", help="write thresholds_b2.json from the stored scores (refuses to run twice)") \
        .set_defaults(fn=cmd_freeze_b2)
    for name, fn, what in (("apply-b2", cmd_apply_b2, "B2 (stricter PASS, post-hoc)"),
                           ("restore-b", cmd_restore_b, "the frozen method B")):
        p = sub.add_parser(name, help=f"app database: {what} thresholds for NEW batches of the cup product")
        p.add_argument("--unit", default="U-01")
        p.set_defaults(fn=fn)
    args = ap.parse_args(argv)
    if args.dataset_set != "photos" and args.cmd in PHOTOS_ONLY:
        raise SystemExit(f"{args.cmd} is for the photos product (P-02) only")
    use_set(args.dataset_set)
    OUT.mkdir(parents=True, exist_ok=True)
    args.fn(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
