"""Area-weighted DK lobe means of vertex-wise whole-window sLORETA RMS."""

import hashlib
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np


@lru_cache(maxsize=1)
def _labels(expected_sha: str) -> np.ndarray:
    path = Path(__file__).resolve().parents[2] / "assets/topomap_3d/fsaverage_ico5_cortex_v1.npz"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha:
        raise ValueError("DK atlas does not match solver surface")
    with np.load(BytesIO(data), allow_pickle=False) as atlas:
        return atlas["atlas_lobes"]


def source_lobe_rms(src, rms: np.ndarray, surface_sha: str):
    labels = _labels(surface_sha)
    values = np.asarray(rms, dtype=np.float64)
    if labels.shape != (20484,) or values.shape != labels.shape or len(src) != 2:
        raise ValueError("Unexpected ico5 layout")
    means = []
    for side, space in enumerate(src):
        ids = space["vertno"]
        if not np.array_equal(ids, np.arange(10242)) or space["use_tris"] is None:
            raise ValueError("Unexpected ico5 vertex order")
        triangles = space["use_tris"]
        a, b, c = space["rr"][triangles].transpose(1, 0, 2)
        third_area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 6
        weights = np.bincount(triangles.ravel(), np.repeat(third_area, 3))
        if weights.shape != ids.shape or not np.all(np.isfinite(weights) & (weights > 0)):
            raise ValueError("Invalid source surface areas")
        idx = ids + side * len(ids)
        means.append([float(np.average(values[idx][mask], weights=weights[mask]))
                      for mask in (labels[idx] == group for group in range(1, 5))])
    names = ("frontal", "parietal", "temporal", "occipital")
    return [(name, left, right, (left - right) / (left + right) * 100 if left + right else None)
            for name, left, right in zip(names, *means, strict=True)]
