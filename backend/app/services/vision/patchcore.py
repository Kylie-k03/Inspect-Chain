"""PatchCore: few-shot anomaly detection from good items only. Owner: P1.

  features  layer2 + layer3 of a pretrained CNN, each averaged over 3x3 neighbourhoods,
            layer3 upsampled to the layer2 grid, concatenated -> one vector per image patch
  bank      greedy k-center coreset of the good samples' patch vectors
  score     each query patch's distance to its nearest bank vector -> anomaly map
            (upsampled to the input size, Gaussian-smoothed); image score = max over the
            pixels NOT covered by glare (recomputed, never just zeroed)

Kept deliberately small (no anomalib) so that:
  * every sample's full patch features are stored, and leave-one-out calibration excludes a
    sample by slicing, without running the network again
  * model_version is a hash of exactly what scores: bank bytes + backbone + input size + settings
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import numpy as np
import torch
import torch.nn.functional as F

from .backbone import load_backbone, to_tensor

DEFAULT_CORESET_RATIO = 0.10
SMOOTH_SIGMA = 4.0
MIN_VALID_FRACTION = 0.5  # below this share of unmasked pixels the scan locks (glare)


@dataclass
class PatchSettings:
    backbone: str = "resnet18"
    input_size: int = 224
    coreset_ratio: float = DEFAULT_CORESET_RATIO
    seed: int = 0
    # preprocessing that must match between fitting and scoring (scoring uses these, not the
    # product's live config, so a later config edit cannot silently shift every score)
    use_clahe: bool = False
    card_target: int = 118
    roi: str = ""  # the inspection region (RoiTemplate JSON) the bank was built on
    gray_card: str = "on"  # "off": photos without a gray card, no normalisation (C-066)
    item_crop: str = ""  # the automatic item crop rule (CaptureConfig.crop_key()), "" = none

    def as_dict(self) -> dict:
        d = {"backbone": self.backbone, "input_size": self.input_size,
             "coreset_ratio": f"{self.coreset_ratio:.6f}", "seed": self.seed,
             "use_clahe": self.use_clahe, "card_target": self.card_target, "roi": self.roi,
             "layers": "layer2+layer3", "pool": "avg3", "smooth_sigma": f"{SMOOTH_SIGMA:.1f}"}
        # added only when not the default, so models built before C-066 keep their version
        if self.gray_card != "on":
            d["gray_card"] = self.gray_card
        if self.item_crop:
            d["item_crop"] = self.item_crop
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "PatchSettings":
        return cls(backbone=d["backbone"], input_size=int(d["input_size"]),
                   coreset_ratio=float(d["coreset_ratio"]), seed=int(d["seed"]),
                   use_clahe=bool(d.get("use_clahe", False)), card_target=int(d.get("card_target", 118)),
                   roi=str(d.get("roi", "")), gray_card=str(d.get("gray_card", "on")),
                   item_crop=str(d.get("item_crop", "")))


@dataclass
class Bank:
    settings: PatchSettings
    memory: np.ndarray  # (M, D) float32 coreset
    grid: tuple[int, int]  # patch grid (h, w)
    origin: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int32))  # (M,) sample index per row
    model_version: str = ""
    sample_ids: list[str] = field(default_factory=list)


# ---- features ---------------------------------------------------------------------------------

@torch.no_grad()
def extract(images: list[np.ndarray], settings: PatchSettings) -> tuple[np.ndarray, tuple[int, int]]:
    """Images (HxWx3 float32 RGB, already preprocessed to input_size) -> (N, P, D) patch features.

    One image per forward pass ON PURPOSE: batched convolutions round differently, so the same
    photo would score differently depending on what else was in the request (or in the setup set).
    """
    net = load_backbone(settings.backbone)
    out = []
    grid = (0, 0)
    for start in range(len(images)):
        x = to_tensor(images[start:start + 1])
        f2, f3 = net(x)
        f2 = F.avg_pool2d(f2, 3, stride=1, padding=1)
        f3 = F.avg_pool2d(f3, 3, stride=1, padding=1)
        f3 = F.interpolate(f3, size=f2.shape[-2:], mode="bilinear", align_corners=False)
        feats = torch.cat([f2, f3], dim=1)  # N, D, h, w
        grid = (feats.shape[2], feats.shape[3])
        out.append(feats.permute(0, 2, 3, 1).reshape(feats.shape[0], -1, feats.shape[1]))
    return torch.cat(out).numpy().astype(np.float32), grid


# ---- coreset ----------------------------------------------------------------------------------

def coreset(features: np.ndarray, ratio: float, seed: int = 0) -> np.ndarray:
    """Greedy k-center selection (indices). Distances on a fixed random projection for speed."""
    n = features.shape[0]
    k = max(1, min(n, int(round(n * ratio))))
    if k >= n:
        return np.arange(n)
    x = torch.from_numpy(features)
    if x.shape[1] > 128:
        g = torch.Generator().manual_seed(seed)
        proj = torch.randn(x.shape[1], 128, generator=g) / 128 ** 0.5
        x = x @ proj
    selected = [0]
    dist = torch.cdist(x, x[0:1]).squeeze(1)
    for _ in range(k - 1):
        i = int(torch.argmax(dist))
        selected.append(i)
        dist = torch.minimum(dist, torch.cdist(x, x[i:i + 1]).squeeze(1))
    return np.array(sorted(selected))


def build_bank(sample_features: np.ndarray, grid: tuple[int, int], settings: PatchSettings,
               sample_ids: list[str]) -> Bank:
    n, p, d = sample_features.shape
    flat = sample_features.reshape(-1, d)
    idx = coreset(flat, settings.coreset_ratio, settings.seed)
    bank = Bank(settings=settings, memory=np.ascontiguousarray(flat[idx]), grid=grid,
                origin=(idx // p).astype(np.int32), sample_ids=list(sample_ids))
    bank.model_version = model_version(bank)
    return bank


def model_version(bank: Bank) -> str:
    h = hashlib.sha256()
    h.update(json.dumps(bank.settings.as_dict(), sort_keys=True).encode())
    h.update(np.ascontiguousarray(bank.memory, dtype=np.float32).tobytes())
    h.update(f"{bank.grid[0]}x{bank.grid[1]}".encode())
    return "pm-" + h.hexdigest()[:12]


# ---- scoring ----------------------------------------------------------------------------------

def _gaussian_kernel(sigma: float) -> torch.Tensor:
    r = int(3 * sigma)
    x = torch.arange(-r, r + 1, dtype=torch.float32)
    k = torch.exp(-(x ** 2) / (2 * sigma ** 2))
    return k / k.sum()


@torch.no_grad()
def anomaly_maps(patches: np.ndarray, memory: np.ndarray, grid: tuple[int, int], input_size: int) -> np.ndarray:
    """(N, P, D) query patches -> (N, input_size, input_size) anomaly maps (float32)."""
    mem = torch.from_numpy(memory)
    maps = []
    for q in patches:
        qt = torch.from_numpy(q)
        d = torch.cat([torch.cdist(qt[i:i + 4096], mem).min(dim=1).values for i in range(0, len(qt), 4096)])
        m = d.reshape(1, 1, *grid)
        m = F.interpolate(m, size=(input_size, input_size), mode="bilinear", align_corners=False)
        k = _gaussian_kernel(SMOOTH_SIGMA)
        m = F.conv2d(F.pad(m, (len(k) // 2,) * 4, mode="reflect"), k.view(1, 1, 1, -1))
        m = F.conv2d(m, k.view(1, 1, -1, 1))
        maps.append(m[0, 0].numpy())
    out = np.stack(maps).astype(np.float32)
    if not np.isfinite(out).all():
        raise FloatingPointError("anomaly map contains NaN or infinite values")
    return out


def masked_score(amap: np.ndarray, glare: np.ndarray | None) -> float | None:
    """Max over pixels not covered by glare; None when too little of the item is visible.
    glare is a boolean mask at the anomaly map's size."""
    if glare is None or not glare.any():
        return float(amap.max())
    valid = ~glare
    if valid.mean() < MIN_VALID_FRACTION:
        return None
    return float(amap[valid].max())


def regions(amap: np.ndarray, level: float, glare: np.ndarray | None,
            min_area_frac: float = 0.001) -> list[tuple[tuple[int, int, int, int], float]]:
    """Connected areas of the map above `level` (outside glare): [((x, y, w, h), % of ROI)].
    Coordinates are pixels of the anomaly map (input_size x input_size)."""
    import cv2

    hot = amap > level
    if glare is not None:
        hot &= ~glare
    n, _, stats, _ = cv2.connectedComponentsWithStats(hot.astype(np.uint8), connectivity=8)
    total = amap.size
    out = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area >= min_area_frac * total:
            out.append(((x, y, w, h), 100.0 * area / total))
    return sorted(out, key=lambda r: -r[1])


def combine_frames(scores: list[float]) -> float:
    """ONE rule for several frames of one item, used by scans AND calibration: the median."""
    return float(np.median(np.asarray(scores, dtype=np.float64)))
