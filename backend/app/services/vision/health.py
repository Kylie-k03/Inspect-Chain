"""Setup-sample health check (P1 Task 5). Owner: P1.

Flags, never deletes: the owner keeps or removes each flagged sample.

  outlier         held-out score far above the group:
                  robust_z = (score - median) / (1.4826 * MAD), flagged when > OUTLIER_Z.
                  MAD has a floor (MAD_FLOOR_REL of the median), so a very tight group does not
                  turn ordinary variation into "outliers".
  near_duplicate  two samples whose mean patch embeddings are much closer than typical pairs
                  (distance < DUP_REL of the median pairwise distance), or identical bytes.
                  Duplicates add nothing to the bank and make calibration over-confident.
"""

from __future__ import annotations

import numpy as np

from ...schemas.detection import SampleFlag
from .measure import six

OUTLIER_Z = 3.5
MAD_FLOOR_REL = 0.05
DUP_REL = 0.10


def outliers(sample_ids: list[str], held: list[float]) -> list[SampleFlag]:
    x = np.asarray(held, dtype=np.float64)
    med = float(np.median(x))
    mad = float(np.median(np.abs(x - med)))
    scale = 1.4826 * max(mad, MAD_FLOOR_REL * max(med, 1e-9))
    flags = []
    for sid, s in zip(sample_ids, x):
        z = (s - med) / scale
        if z > OUTLIER_Z:
            flags.append(SampleFlag(sample_id=sid, reason="outlier",
                                    detail="looks different from the other good samples: check it is really good "
                                           "and photographed the same way",
                                    heldout_score=six(s), robust_z=six(z)))
    return flags


def near_duplicates(sample_ids: list[str], features: np.ndarray, shas: list[str] | None = None) -> list[SampleFlag]:
    """features: (N, P, D) patch features in sample order."""
    n = len(sample_ids)
    flags: list[SampleFlag] = []
    seen: set[str] = set()
    if shas:
        first: dict[str, str] = {}
        for sid, sha in zip(sample_ids, shas):
            if sha in first:
                flags.append(SampleFlag(sample_id=sid, reason="near_duplicate",
                                        detail="the same photo was added twice", duplicate_of=first[sha]))
                seen.add(sid)
            else:
                first[sha] = sid
    if n < 3:
        return flags
    emb = features.mean(axis=1).astype(np.float64)
    d = np.sqrt(np.maximum(((emb[:, None, :] - emb[None, :, :]) ** 2).sum(-1), 0))
    iu = np.triu_indices(n, 1)
    typical = float(np.median(d[iu]))
    if typical <= 0:
        return flags
    for i, j in zip(*iu):
        sid = sample_ids[j]
        if sid in seen or d[i, j] >= DUP_REL * typical:
            continue
        seen.add(sid)
        flags.append(SampleFlag(sample_id=sid, reason="near_duplicate",
                                detail="almost the same as another sample: use a different item, or keep only one",
                                duplicate_of=sample_ids[i]))
    return flags
