"""Real vision service (Section 3.3). Owner: P1.

Contract functions: detect, rescan_score, calibrate, health_check, current_model, pending_scans.
Setup (owner screens, via api/samples.py): add_sample, list_samples, set_sample, train,
model_history.

One path for every image, fitting and scoring alike:
  quality gate (decode, gray card, normalise, ROI) -> align to the product template ->
  glare mask -> preprocess() -> backbone features -> distance to the memory bank
Scoring uses the preprocessing settings stored WITH the model, never the live product config,
so a config edit after training cannot shift scores under the same model_version.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from decimal import Decimal

import cv2
import numpy as np
from sqlalchemy import select, update

from ...config import get_settings
from ...core.errors import DomainError
from ...db.models_core import Product
from ...db.models_vision import ScoredScan, SetupSample, VisionModel
from ...db.session import SessionLocal, WriteSession
from ...schemas.common import utc_now_ms
from ...schemas.detection import DetectionResult, GateResult, Region, SampleFlag, Thresholds
from ..capture import config as capture_config
from ..capture.config import CaptureConfig, ProductCapture
from ..capture.quality_gate import MSG, run_gate
from . import severity, store
from .align import align_to_template
from .calibration import MIN_SAMPLES, heldout_scores, thresholds_from
from .glare import glare_mask
from .health import near_duplicates, outliers
from .measure import six
from .patchcore import (
    Bank,
    PatchSettings,
    anomaly_maps,
    build_bank,
    combine_frames,
    extract,
    masked_score,
)
from .preprocess import preprocess

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_FRAMES = 5
TEMPLATE_MAX_SIDE = 512
# A defect's area is measured where the map is above BOTH the PASS threshold and this fraction of
# the item's own peak. The map is smooth, so "everything above PASS" includes a wide halo and
# overstates the area (scripts/eval.py measures this against labelled areas).
REGION_PEAK_FRACTION = 0.5


# ---- one preparation path -----------------------------------------------------------------------

@dataclass
class Prepared:
    gate: GateResult
    x: np.ndarray | None = None  # network input, RGB float32 S x S x 3
    glare: np.ndarray | None = None  # bool S x S
    roi: np.ndarray | None = None  # normalised (aligned) ROI crop, BGR


def _check_frame(frame: bytes) -> None:
    if not isinstance(frame, (bytes, bytearray)) or not frame:
        raise DomainError("BAD_SHAPE", "empty frame")
    if len(frame) > MAX_IMAGE_BYTES:
        raise DomainError("BAD_SHAPE", "image larger than 15 MB")


def _roi_key(pc: ProductCapture) -> str:
    return pc.roi.model_dump_json() if pc.roi else ""


def _settings_for(pc: ProductCapture) -> PatchSettings:
    c = pc.config
    return PatchSettings(backbone=get_settings().VISION_BACKBONE, input_size=c.input_size,
                         use_clahe=c.use_clahe, card_target=c.card_target, roi=_roi_key(pc),
                         gray_card=c.gray_card, item_crop=c.crop_key())


def _with_model_prep(pc: ProductCapture, settings: PatchSettings) -> ProductCapture:
    """The product's capture config with every preprocessing setting taken from the MODEL
    (input size, CLAHE, card target, gray card on/off, item crop rule)."""
    cfg = pc.config.model_copy(update={"input_size": settings.input_size, "use_clahe": settings.use_clahe,
                                       "card_target": settings.card_target, "gray_card": settings.gray_card,
                                       **CaptureConfig.crop_update(settings.item_crop)})
    return pc.model_copy(update={"config": cfg})


def _template(roi: np.ndarray) -> np.ndarray:
    h, w = roi.shape[:2]
    f = min(1.0, TEMPLATE_MAX_SIDE / max(h, w))
    return roi if f == 1.0 else cv2.resize(roi, (int(w * f), int(h * f)), interpolation=cv2.INTER_AREA)


def prepare(frame: bytes, pc: ProductCapture, template: np.ndarray | None) -> Prepared:
    d = run_gate(frame, pc)
    if not d.result.ok or d.roi is None:
        return Prepared(d.result)
    roi, aligned = d.roi, None
    if pc.config.align and template is not None:
        roi, aligned = align_to_template(roi, template, pc.config.min_align_matches)
    s = pc.config.input_size
    mask = glare_mask(roi, pc.config)
    g = cv2.resize(mask.astype(np.uint8), (s, s), interpolation=cv2.INTER_NEAREST).astype(bool)
    return Prepared(d.result.model_copy(update={"aligned": aligned}), preprocess(roi, pc.config), g, roi)


def _reason(gate: GateResult) -> str:
    failed = {k for k, v in gate.checks.items() if v == "fail"}
    return "glare_lock" if failed == {"glare"} else "gate_failed"


# ---- models in the database ---------------------------------------------------------------------

def _current_row(product_id: str) -> VisionModel | None:
    with SessionLocal() as s:
        return s.scalar(select(VisionModel).where(VisionModel.product_id == product_id,
                                                  VisionModel.is_current.is_(True)))


def _thresholds(row: VisionModel) -> Thresholds:
    if not row.thresholds_json:
        raise DomainError("NO_MODEL", f"model {row.model_version} has no calibration")
    t = Thresholds.model_validate_json(row.thresholds_json)
    if t.model_version != row.model_version:  # thresholds never score under another model's name
        raise DomainError("NO_MODEL", f"the stored thresholds belong to model {t.model_version}, "
                                      f"not {row.model_version}: calibrate this model again",
                          {"model_version": row.model_version, "thresholds_for": t.model_version})
    return t


# ---- scoring ------------------------------------------------------------------------------------

def _not_ok(reason: str, gate: GateResult, row: VisionModel, t: Thresholds) -> DetectionResult:
    return DetectionResult(ok=False, reason=reason, score=None, anomaly_map_path=None,
                           glare_masked_pct="0.000000", regions=[], model_version=row.model_version,
                           threshold_pass=t.threshold_pass, threshold_unsure=t.threshold_unsure, gate=gate)


def _save_heatmap(row: VisionModel, frame: bytes, amap: np.ndarray, t: Thresholds) -> str:
    rel = f"heatmaps/{row.product_id}/{row.model_version}-{hashlib.sha256(frame).hexdigest()[:24]}.png"
    top = max(float(t.threshold_unsure) * 1.25, 1e-6)
    img = cv2.applyColorMap(np.clip(amap / top * 255.0, 0, 255).astype(np.uint8), cv2.COLORMAP_JET)
    path = store.data_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img)
    return rel


@dataclass
class Scored:
    result: DetectionResult
    rep: int = 0  # index of the frame whose score is the median (its map, regions, hash are used)
    inference_sha256: str | None = None  # sha256 of the exact network input of that frame


def score_with(frames: list[bytes], row: VisionModel) -> DetectionResult:
    return _score(frames, row).result


def _score(frames: list[bytes], row: VisionModel, level: str | None = None) -> Scored:
    """Score 1-5 frames of ONE item with the given model (median of the frame scores).
    level: the threshold above which areas count as defect regions (default: the model's
    PASS threshold; scans pass the batch's pinned one)."""
    if not frames or len(frames) > MAX_FRAMES:
        raise DomainError("BAD_SHAPE", f"send 1 to {MAX_FRAMES} frames")
    for f in frames:
        _check_frame(f)
    t = _thresholds(row)
    m = store.load(row.path)
    settings = m.bank.settings
    pc = _with_model_prep(capture_config.load(row.product_id), settings)
    if _roi_key(pc) != settings.roi:
        raise DomainError("NO_MODEL", "the inspection region changed after this model was built: rebuild the model",
                          {"model_version": row.model_version})
    preps = [prepare(f, pc, m.template) for f in frames]
    for p in preps:
        if not p.gate.ok:
            return Scored(_not_ok(_reason(p.gate), p.gate, row, t))
    feats, grid = extract([p.x for p in preps], settings)
    if grid != m.bank.grid:
        raise DomainError("NO_MODEL", "memory bank was built with a different patch grid")
    maps = anomaly_maps(feats, m.bank.memory, grid, settings.input_size)
    scores = [masked_score(mp, p.glare) for mp, p in zip(maps, preps)]
    for p, sc in zip(preps, scores):
        if sc is None:  # too much of the item is hidden by glare to score honestly
            checks = {**p.gate.checks, "glare": "fail"}
            gate = p.gate.model_copy(update={"ok": False, "checks": checks,
                                             "messages": [*p.gate.messages, MSG["glare"]]})
            return Scored(_not_ok("glare_lock", gate, row, t))
    final = combine_frames(scores)
    rep = int(np.argmin([abs(sc - final) for sc in scores]))
    score = six(final)
    level = level or t.threshold_pass
    regs = []
    if Decimal(score) > Decimal(level):
        cut = max(float(level), REGION_PEAK_FRACTION * float(scores[rep]))
        regs = [Region(box=box, area_pct_of_roi=six(area))
                for box, area in severity.measure(maps[rep], cut, preps[rep].glare, preps[rep].x,
                                                  m.colour_mean, m.colour_std)]
    result = DetectionResult(
        ok=True, reason=None, score=score,
        anomaly_map_path=_save_heatmap(row, frames[rep], maps[rep], t),
        glare_masked_pct=six(100.0 * float(preps[rep].glare.mean())), regions=regs,
        model_version=row.model_version, threshold_pass=t.threshold_pass,
        threshold_unsure=t.threshold_unsure, gate=preps[rep].gate)
    inference = hashlib.sha256(np.ascontiguousarray(preps[rep].x, dtype=np.float32).tobytes()).hexdigest()
    return Scored(result, rep, inference)


def score_for_scan(frames: list[bytes], model_ref: str, threshold_pass: str) -> tuple[DetectionResult, int, str | None]:
    """For the scan route: score with the batch's pinned model, regions measured at the batch's
    pinned PASS threshold. Returns (result, index of the representative frame, sha256 of its
    exact network input)."""
    s = _score(frames, model_row(model_ref), threshold_pass)
    return s.result, s.rep, s.inference_sha256


def read_lot_card(frame: bytes, roi: dict | None) -> str | None:
    from ...schemas.batch import RoiTemplate
    from .lotcard import read_lot_card as read

    return read(frame, RoiTemplate.model_validate(roi) if roi else None)


def model_row(model_version: str) -> VisionModel:
    with SessionLocal() as s:
        row = s.get(VisionModel, model_version)
    if row is None:
        raise DomainError("NO_MODEL", f"unknown model {model_version}")
    return row


def detect(frames: list[bytes], product_id: str) -> DetectionResult:
    row = _current_row(product_id)
    if row is None:
        raise DomainError("NO_MODEL", f"no memory bank for product {product_id}: add good samples and build the model")
    return score_with(frames, row)


def rescan_score(frames: list[bytes], model_ref: str) -> DetectionResult:
    return score_with(frames, model_row(model_ref))


# ---- setup samples ------------------------------------------------------------------------------

def sample_out(r: SetupSample) -> dict:
    return {"sample_id": r.sample_id, "product_id": r.product_id, "image_sha256": r.image_sha256,
            "status": r.status, "kept": r.kept, "note": r.note, "created_at": r.created_at}


def add_sample(unit_id: str, product_id: str, image: bytes, created_by: str) -> dict:
    """Store one good photo after it passes the quality gate (a bad photo is refused, with the
    gate's instructions, and nothing is stored)."""
    _check_frame(image)
    gate = run_gate(image, capture_config.load(product_id)).result
    if not gate.ok:
        code = "GLARE_LOCK" if _reason(gate) == "glare_lock" else "GATE_FAILED"
        raise DomainError(code, "the sample photo did not pass the quality check",
                          {"messages": gate.messages, "checks": gate.checks})
    sha = hashlib.sha256(image).hexdigest()
    rel = store.sample_rel(unit_id, product_id, sha)
    path = store.data_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(image)
    row = SetupSample(sample_id=f"S-{uuid.uuid4().hex[:12]}", unit_id=unit_id, product_id=product_id,
                      image_sha256=sha, path=rel, status="active", kept=False, created_by=created_by,
                      created_at=utc_now_ms())
    with WriteSession.begin() as s:
        s.add(row)
    return sample_out(row)


def _active_samples(product_id: str) -> list[SetupSample]:
    with SessionLocal() as s:
        return list(s.scalars(select(SetupSample).where(SetupSample.product_id == product_id,
                                                        SetupSample.status == "active")
                              .order_by(SetupSample.created_at, SetupSample.sample_id)))


def list_samples(product_id: str) -> list[dict]:
    with SessionLocal() as s:
        rows = s.scalars(select(SetupSample).where(SetupSample.product_id == product_id)
                         .order_by(SetupSample.created_at, SetupSample.sample_id))
        return [sample_out(r) for r in rows]


def set_sample(product_id: str, sample_id: str, *, status: str | None = None, kept: bool | None = None,
               note: str | None = None) -> dict:
    """Owner decision on a flagged sample: keep it (flag hidden from now on) or remove it from
    the next model. Never deletes the photo."""
    with WriteSession.begin() as s:
        r = s.get(SetupSample, sample_id)
        if r is None or r.product_id != product_id:
            raise DomainError("NOT_FOUND", f"sample {sample_id} not found")
        if status is not None:
            r.status = status
        if kept is not None:
            r.kept = kept
        if note is not None:
            r.note = note
        return sample_out(r)


# ---- fitting and calibration --------------------------------------------------------------------

@dataclass
class Fit:
    bank: Bank
    features: np.ndarray
    glare: np.ndarray
    template: np.ndarray | None
    ids: list[str]
    shas: list[str]
    held: list[float]
    skipped: list[tuple[str, list[str]]]  # (sample_id, gate messages)
    colour: tuple[np.ndarray, np.ndarray] | None = None  # good-sample colour mean / std


def _fit(product_id: str, samples: list[SetupSample], *, strict: bool) -> Fit:
    pc = capture_config.load(product_id)
    settings = _settings_for(pc)
    template = None
    preps, ids, shas, skipped = [], [], [], []
    for smp in samples:
        try:
            frame = (store.data_dir() / smp.path).read_bytes()
        except OSError:
            skipped.append((smp.sample_id, ["The photo file is missing: add the sample again"]))
            continue
        if template is None:
            d = run_gate(frame, pc)
            if d.result.ok and d.roi is not None:
                template = _template(d.roi)
        p = prepare(frame, pc, template)
        if not p.gate.ok:
            skipped.append((smp.sample_id, p.gate.messages))
            continue
        preps.append(p)
        ids.append(smp.sample_id)
        shas.append(smp.image_sha256)
    if strict and skipped:
        raise DomainError("GATE_FAILED", "some samples no longer pass the quality check: remove or replace them",
                          {"samples": [{"sample_id": sid, "messages": msgs} for sid, msgs in skipped]})
    if len(preps) < 2:
        raise DomainError("TOO_FEW_SAMPLES", f"{len(preps)} usable good samples", {"have": len(preps), "need": MIN_SAMPLES})
    feats, grid = extract([p.x for p in preps], settings)
    bank = build_bank(feats, grid, settings, ids)
    glare = np.stack([p.glare for p in preps])
    held = heldout_scores(feats, bank, list(glare))
    colour = severity.colour_stats(np.stack([p.x for p in preps]))
    return Fit(bank, feats, glare, template, ids, shas, held, skipped, colour)


def _record(row: VisionModel, t: Thresholds) -> None:
    row.thresholds_json = t.model_dump_json()
    row.history_json = json.dumps([*json.loads(row.history_json or "[]"), t.model_dump()], sort_keys=True)


def train(product_id: str, make_current: bool = True) -> Thresholds:
    """Build the memory bank from the active samples and calibrate it. make_current=False
    builds a candidate (for an approval's before/after) that only activate_model() switches on."""
    samples = _active_samples(product_id)
    if len(samples) < MIN_SAMPLES:
        raise DomainError("TOO_FEW_SAMPLES", f"{len(samples)} good samples; at least {MIN_SAMPLES} are needed",
                          {"have": len(samples), "need": MIN_SAMPLES})
    fit = _fit(product_id, samples, strict=True)
    version = fit.bank.model_version
    t = thresholds_from(fit.held, product_id, version)
    rel = store.bank_rel(product_id, version)
    store.save(rel, store.LoadedModel(bank=fit.bank, features=fit.features, glare=fit.glare,
                                      template=fit.template, sample_ids=fit.ids, sample_shas=fit.shas,
                                      colour_mean=fit.colour[0], colour_std=fit.colour[1]))
    store.load.cache_clear()
    with WriteSession.begin() as s:
        product = s.get(Product, product_id)
        if product is None:
            raise DomainError("NOT_FOUND", f"product {product_id} not found")
        if make_current:
            s.execute(update(VisionModel).where(VisionModel.product_id == product_id,
                                                VisionModel.is_current.is_(True)).values(is_current=False))
            s.flush()
        row = s.get(VisionModel, version)
        if row is None:
            row = VisionModel(model_version=version, unit_id=product.unit_id, product_id=product_id, path=rel,
                              settings_json=json.dumps(fit.bank.settings.as_dict(), sort_keys=True),
                              sample_ids_json=json.dumps(fit.ids), history_json="[]",
                              created_at=utc_now_ms(), is_current=False)
            s.add(row)
        if make_current:
            row.is_current = True
        _record(row, t)
    return t


def apply_thresholds(product_id: str, t: Thresholds) -> dict:
    """Store thresholds computed elsewhere (labelled calibration, C-067) as the model's latest
    calibration. Refused with NO_MODEL unless the model exists for this product, its files load
    and its version is exactly t.model_version: thresholds never move to another model."""
    if t.product_id != product_id:
        raise DomainError("NO_MODEL", f"thresholds are for product {t.product_id}, not {product_id}")
    if not Decimal(0) < Decimal(t.threshold_pass) < Decimal(t.threshold_unsure):
        raise DomainError("BAD_SCORE", "thresholds must satisfy 0 < pass < unsure")
    with WriteSession.begin() as s:
        row = s.get(VisionModel, t.model_version)
        if row is None or row.product_id != product_id:
            raise DomainError("NO_MODEL", f"no model {t.model_version} for product {product_id}: "
                                          "the thresholds belong to a model that is not installed",
                              {"model_version": t.model_version})
        store.load(row.path)  # raises NO_MODEL when the bank is missing or changed on disk
        _record(row, t)
        version = row.model_version
    return {"model_version": version, "threshold_pass": t.threshold_pass,
            "threshold_unsure": t.threshold_unsure, "status": t.status, "method": t.method}


def activate_model(product_id: str, model_version: str) -> dict:
    """Make an already built model current (after the owner approved it). New batches pin it;
    running batches keep the model they pinned."""
    with WriteSession.begin() as s:
        row = s.get(VisionModel, model_version)
        if row is None or row.product_id != product_id:
            raise DomainError("NOT_FOUND", f"model {model_version} not found")
        s.execute(update(VisionModel).where(VisionModel.product_id == product_id,
                                            VisionModel.is_current.is_(True)).values(is_current=False))
        s.flush()
        row.is_current = True
    return current_model(product_id)


def samples_since_current(product_id: str) -> int:
    """Active samples that the current model was NOT built from."""
    row = _current_row(product_id)
    used = set(json.loads(row.sample_ids_json)) if row else set()
    return sum(1 for s in _active_samples(product_id) if s.sample_id not in used)


def _matches(row: VisionModel, samples: list[SetupSample]) -> bool:
    """The model was built from exactly these samples, on the product's current region."""
    same_samples = json.loads(row.sample_ids_json) == [s.sample_id for s in samples]
    same_roi = json.loads(row.settings_json).get("roi", "") == _roi_key(capture_config.load(row.product_id))
    return same_samples and same_roi


def calibrate(product_id: str) -> Thresholds:
    """Held-out thresholds for the current model. Rebuilds the model first when the active
    samples changed since it was built (or when there is none)."""
    row = _current_row(product_id)
    samples = _active_samples(product_id)
    if row is None or not _matches(row, samples):
        return train(product_id)
    m = store.load(row.path)
    t = thresholds_from(heldout_scores(m.features, m.bank, list(m.glare)), product_id, row.model_version)
    with WriteSession.begin() as s:
        _record(s.get(VisionModel, row.model_version), t)
    return t


def health_check(product_id: str) -> list[SampleFlag]:
    samples = _active_samples(product_id)
    if len(samples) < 3:
        return []
    row = _current_row(product_id)
    if row is not None and _matches(row, samples):
        m = store.load(row.path)
        ids, feats, shas = m.sample_ids, m.features, m.sample_shas
        held, skipped = heldout_scores(m.features, m.bank, list(m.glare)), []
    else:
        fit = _fit(product_id, samples, strict=False)
        ids, feats, shas, held, skipped = fit.ids, fit.features, fit.shas, fit.held, fit.skipped
    flags = [SampleFlag(sample_id=sid, reason="quality", detail="; ".join(msgs) or "the photo did not pass the quality check")
             for sid, msgs in skipped]
    flags += outliers(ids, held) + near_duplicates(ids, feats, shas)
    kept = {s.sample_id for s in samples if s.kept}
    return [f for f in flags if f.sample_id not in kept]


def current_model(product_id: str) -> dict:
    row = _current_row(product_id)
    if row is None:
        raise DomainError("NO_MODEL", f"no memory bank for product {product_id}: add good samples and build the model")
    t = _thresholds(row)
    return {"model_version": row.model_version, "threshold_pass": t.threshold_pass,
            "threshold_unsure": t.threshold_unsure, "status": t.status}


def threshold_label(model_version: str | None, threshold_pass: str | None,
                    threshold_unsure: str | None) -> str | None:
    """The label (`warning`) of the labelled thresholds (C-067, `method` set) a batch pinned,
    found in the model's calibration history by the pinned numbers; None for the C-051 rule or
    when nothing matches. Display only (C-070): the batch pins the numbers, not this text."""
    if not (model_version and threshold_pass and threshold_unsure):
        return None
    with SessionLocal() as s:
        row = s.get(VisionModel, model_version)
        history = json.loads(row.history_json or "[]") if row is not None else []
    for t in reversed(history):  # the latest calibration with these numbers
        if (t.get("threshold_pass"), t.get("threshold_unsure")) == (threshold_pass, threshold_unsure):
            return t.get("warning") if t.get("method") else None
    return None


def model_history(product_id: str) -> list[dict]:
    with SessionLocal() as s:
        rows = s.scalars(select(VisionModel).where(VisionModel.product_id == product_id)
                         .order_by(VisionModel.created_at, VisionModel.model_version))
        return [{"model_version": r.model_version, "created_at": r.created_at, "is_current": r.is_current,
                 "n_samples": len(json.loads(r.sample_ids_json)), "settings": json.loads(r.settings_json),
                 "calibrations": json.loads(r.history_json or "[]")} for r in rows]


def pending_scans(batch_id: str) -> list[str]:
    with SessionLocal() as s:
        return list(s.scalars(select(ScoredScan.serial_id).where(ScoredScan.batch_id == batch_id,
                                                                 ScoredScan.status == "pending")
                              .order_by(ScoredScan.seq)))


DRIFT_RECENT = 50
DRIFT_MIN = 20
DRIFT_WATCH, DRIFT_ALERT = 0.35, 0.70
DRIFT_TEXT = {
    "not_enough": "Not enough recent scans with this model to judge drift yet.",
    "ok": "Good items score like the setup samples did.",
    "watch": "Good items are scoring closer to the PASS limit than at setup: check the light, the camera position and the gray card.",
    "drift": "Good items now score close to the PASS limit: expect false FAILs. Fix the setup (light, camera, gray card) or add new good samples and rebuild the model.",
}


def drift(product_id: str) -> dict:
    """Task 9: are good items drifting towards the PASS limit? Uses the last DRIFT_RECENT scans
    the detector passed with the current model. position = (recent median - held-out median) /
    (PASS threshold - held-out median): 0 = like setup, 1 = at the limit."""
    from ...db.models_core import Batch

    row = _current_row(product_id)
    if row is None:
        raise DomainError("NO_MODEL", f"no model for product {product_id}")
    t = _thresholds(row)
    with SessionLocal() as s:
        recent = list(s.execute(
            select(ScoredScan.ai_verdict, ScoredScan.score).join(Batch, Batch.batch_id == ScoredScan.batch_id)
            .where(Batch.product_id == product_id, ScoredScan.model_version == row.model_version)
            .order_by(ScoredScan.created_at.desc(), ScoredScan.seq.desc()).limit(DRIFT_RECENT)))
    good = [float(score) for verdict, score in recent if verdict == "pass"]
    out = {"product_id": product_id, "model_version": row.model_version, "recent_scans": len(recent),
           "recent_passed": len(good), "heldout_median": t.heldout_median, "threshold_pass": t.threshold_pass,
           "recent_median": None, "position": None,
           "flagged_share": six(sum(v != "pass" for v, _ in recent) / len(recent)) if recent else None}
    if len(good) < DRIFT_MIN:
        return {**out, "status": "not_enough", "message": DRIFT_TEXT["not_enough"]}
    med, base, limit = float(np.median(good)), float(t.heldout_median), float(t.threshold_pass)
    position = (med - base) / max(limit - base, 1e-9)
    status = "ok" if position < DRIFT_WATCH else "watch" if position < DRIFT_ALERT else "drift"
    return {**out, "recent_median": six(med), "position": f"{position:.3f}", "status": status,
            "message": DRIFT_TEXT[status]}


def warm_up() -> None:
    """Load the backbone and run one dummy image through it (called at app startup)."""
    import logging

    try:
        settings = PatchSettings(backbone=get_settings().VISION_BACKBONE)
        extract([np.zeros((settings.input_size, settings.input_size, 3), np.float32)], settings)
    except Exception:  # noqa: BLE001 - a failed warm-up only means the first scan is slower
        logging.getLogger("inspect_chain").exception("vision warm-up failed")


# ---- contract test hooks (tests/contract/test_vision_contract.py) ------------------------------

def contract_setup(product_id: str) -> None:
    from .testing import jpeg, make_product, make_scene

    make_product(product_id)
    if _current_row(product_id) is not None:
        return
    for i in range(MIN_SAMPLES + 2):
        add_sample("U-TEST", product_id, jpeg(make_scene(seed=100 + i)), "contract")
    train(product_id)


def contract_good_frame() -> bytes:
    from .testing import jpeg, make_scene

    return jpeg(make_scene(seed=999))
