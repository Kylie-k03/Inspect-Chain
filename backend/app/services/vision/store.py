"""Model files on disk. Owner: P1.

<DATA_DIR>/memory_bank/<product>/<model_version>/
    bank.npz       coreset rows, origin (sample index per row), patch grid
    samples.npz    every setup sample's full patch features + glare mask (for held-out
                   calibration and the health check without running the network again)
    template.png   the alignment template (normalised ROI of the first sample)
    meta.json      settings, model_version, sample ids and hashes

Loading recomputes model_version from bank.npz and refuses a mismatch, so a swapped or
corrupted bank can never score under another model's name.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from ...config import get_settings
from ...core.errors import DomainError
from .patchcore import Bank, PatchSettings, model_version


@dataclass
class LoadedModel:
    bank: Bank
    features: np.ndarray  # (N, P, D)
    glare: np.ndarray  # (N, S, S) bool
    template: np.ndarray | None
    sample_ids: list[str]
    sample_shas: list[str]
    colour_mean: np.ndarray | None = None  # per-channel colour of the good samples (severity.py)
    colour_std: np.ndarray | None = None


def data_dir() -> Path:
    return get_settings().DATA_DIR


def bank_rel(product_id: str, version: str) -> str:
    return f"memory_bank/{product_id}/{version}"


def sample_rel(unit_id: str, product_id: str, sha: str) -> str:
    return f"setup_samples/{unit_id}/{product_id}/{sha}"


def save(rel: str, m: LoadedModel) -> None:
    d = data_dir() / rel
    d.mkdir(parents=True, exist_ok=True)
    b = m.bank
    np.savez(d / "bank.npz", memory=b.memory, origin=b.origin, grid=np.array(b.grid, np.int32))
    extra = {} if m.colour_mean is None else {"colour_mean": m.colour_mean, "colour_std": m.colour_std}
    np.savez(d / "samples.npz", features=m.features, glare=m.glare, **extra)
    if m.template is not None:
        cv2.imwrite(str(d / "template.png"), m.template)
    meta = {"model_version": b.model_version, "settings": b.settings.as_dict(),
            "sample_ids": m.sample_ids, "sample_shas": m.sample_shas}
    (d / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")


@lru_cache(maxsize=8)
def load(rel: str) -> LoadedModel:
    d = data_dir() / rel
    try:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        with np.load(d / "bank.npz") as z:
            memory, origin, grid = z["memory"], z["origin"], tuple(int(v) for v in z["grid"])
        with np.load(d / "samples.npz") as z:
            features, glare = z["features"], z["glare"]
            colour_mean = z["colour_mean"] if "colour_mean" in z.files else None
            colour_std = z["colour_std"] if "colour_std" in z.files else None
    except (OSError, KeyError, ValueError, EOFError, zipfile.BadZipFile) as exc:  # missing, truncated, corrupted
        raise DomainError("NO_MODEL", f"memory bank files missing or unreadable: {rel}") from exc
    bank = Bank(settings=PatchSettings.from_dict(meta["settings"]), memory=memory, grid=grid,
                origin=origin, sample_ids=meta["sample_ids"])
    bank.model_version = model_version(bank)
    if bank.model_version != meta["model_version"]:
        raise DomainError("NO_MODEL", "memory bank does not match its model version (changed on disk)",
                          {"expected": meta["model_version"], "found": bank.model_version})
    tp = d / "template.png"
    template = cv2.imread(str(tp), cv2.IMREAD_COLOR) if tp.exists() else None
    return LoadedModel(bank=bank, features=features, glare=glare, template=template,
                       sample_ids=meta["sample_ids"], sample_shas=meta["sample_shas"],
                       colour_mean=colour_mean, colour_std=colour_std)
