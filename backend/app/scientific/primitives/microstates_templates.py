"""Microstate ordering, polarity normalization, and signal helpers.

The fitted maps are data-driven. They are assigned stable MS1...MS7
identifiers and are not claims that a map matches a literature canonical
template.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
DATA_DRIVEN_MICROSTATE_META: tuple[tuple[str, str, str], ...] = (
    ("MS1", "数据驱动状态 MS1", "#EF4444"),
    ("MS2", "数据驱动状态 MS2", "#3B82F6"),
    ("MS3", "数据驱动状态 MS3", "#10B981"),
    ("MS4", "数据驱动状态 MS4", "#F59E0B"),
    ("MS5", "数据驱动状态 MS5", "#8B5CF6"),
    ("MS6", "数据驱动状态 MS6", "#EC4899"),
    ("MS7", "数据驱动状态 MS7", "#06B6D4"),
)


def _normalize_spatial_map(vec: np.ndarray) -> np.ndarray:
    centered = np.asarray(vec, dtype=np.float64) - float(np.mean(vec))
    norm = float(np.linalg.norm(centered))
    if not np.isfinite(norm) or norm <= 1e-12:
        return np.zeros_like(centered)
    return centered / norm


def build_synthetic_test_maps(coords_xy: np.ndarray) -> np.ndarray:
    """Build deterministic artificial maps for algorithm tests only."""
    xy = np.asarray(coords_xy, dtype=np.float64)
    if xy.ndim != 2 or xy.shape[1] != 2 or xy.shape[0] < 4:
        raise ValueError("电极 2D 坐标矩阵形状无效")
    x = xy[:, 0]
    y = xy[:, 1]
    raw_templates = (
        x - y,
        -x - y,
        -y,
        np.exp(-(x ** 2 + (y + 0.25) ** 2) / (2.0 * (0.45 ** 2))),
    )
    return np.vstack([_normalize_spatial_map(item) for item in raw_templates])


def order_data_driven_microstates(
    cluster_centers: np.ndarray,
    coords_xy: np.ndarray,
    cluster_gevs: np.ndarray,
) -> tuple[list[int], list[bool], list[str], list[str], list[str]]:
    """Return a deterministic data-driven order and polarity for fitted maps.

    ``coords_xy`` is accepted for source compatibility but deliberately does
    not influence the labels.  Spatial coordinates cannot establish the
    literature identity without a validated reference template set.
    States are ordered by descending GEV (then original cluster index), and
    polarity is fixed by making the largest-magnitude channel positive.
    """
    centers = np.asarray(cluster_centers, dtype=np.float64)
    n_clusters = int(centers.shape[0])
    if n_clusters < 4 or n_clusters > len(DATA_DRIVEN_MICROSTATE_META):
        raise ValueError(f"微状态聚类数 K 必须在 4 到 {len(DATA_DRIVEN_MICROSTATE_META)} 之间")

    gevs = np.asarray(cluster_gevs, dtype=np.float64)
    if gevs.shape != (n_clusters,):
        raise ValueError("cluster_gevs 数量必须与聚类中心一致")
    order = sorted(range(n_clusters), key=lambda idx: (-float(gevs[idx]), idx))
    normalized = np.vstack([_normalize_spatial_map(row) for row in centers])
    invert_flags = [
        bool(normalized[idx, int(np.argmax(np.abs(normalized[idx])))] < 0.0)
        for idx in order
    ]
    labels = [DATA_DRIVEN_MICROSTATE_META[i][0] for i in range(n_clusters)]
    titles = [DATA_DRIVEN_MICROSTATE_META[i][1] for i in range(n_clusters)]
    colors = [DATA_DRIVEN_MICROSTATE_META[i][2] for i in range(n_clusters)]
    return order, invert_flags, labels, titles, colors


def merge_bad_intervals(intervals: list[tuple[int, int]], total_samples: int) -> list[tuple[int, int]]:
    clamped = [
        (max(0, int(s)), min(total_samples, int(e)))
        for s, e in intervals
        if int(e) > int(s) and int(s) < total_samples and int(e) > 0
    ]
    if not clamped:
        return []
    clamped.sort()
    merged = [clamped[0]]
    for start, end in clamped[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def extract_non_finite_intervals(values_v: np.ndarray) -> list[tuple[int, int]]:
    bad_rows = ~np.all(np.isfinite(values_v), axis=1)
    if not np.any(bad_rows):
        return []
    padded = np.concatenate(([False], bad_rows, [False]))
    starts = np.flatnonzero(~padded[:-1] & padded[1:])
    ends = np.flatnonzero(padded[:-1] & ~padded[1:])
    return [(int(s), int(e)) for s, e in zip(starts, ends, strict=True)]


def interpolate_bad_intervals_for_filtering(
    values_v: np.ndarray,
    bad_intervals: Sequence[tuple[int, int]],
) -> np.ndarray:
    """Linearly bridge masked bad intervals on a temporary copy so FIR filtering does not ring."""
    clean = np.array(values_v, dtype=np.float64, copy=True)
    n_samples, n_channels = clean.shape
    if not bad_intervals and np.all(np.isfinite(clean)):
        return clean

    bad_mask = ~np.all(np.isfinite(clean), axis=1)
    for start, end in bad_intervals:
        bad_mask[max(0, start):min(n_samples, end)] = True

    good_idx = np.flatnonzero(~bad_mask)
    if good_idx.size == 0:
        clean[:] = 0.0
        return clean

    all_idx = np.arange(n_samples, dtype=np.float64)
    bad_idx = np.flatnonzero(bad_mask)
    for ch in range(n_channels):
        col = clean[:, ch]
        good_vals = col[good_idx]
        if not np.all(np.isfinite(good_vals)):
            finite_mask = np.isfinite(col)
            if not np.any(finite_mask):
                col[:] = 0.0
                continue
            col[:] = np.interp(all_idx, all_idx[finite_mask], col[finite_mask])
        else:
            col[bad_idx] = np.interp(bad_idx, good_idx, good_vals)
    return clean


def compute_dominant_sequence(transition_no_self: np.ndarray, labels: Sequence[str]) -> str:
    k = len(labels)
    if k == 0 or transition_no_self.size == 0:
        return "-"
    mat = np.array(transition_no_self, dtype=np.float64, copy=True)
    np.fill_diagonal(mat, -1.0)
    best_i, best_j = np.unravel_index(int(np.argmax(mat)), mat.shape)
    if mat[best_i, best_j] <= 0.0:
        return labels[0]
    path = [int(best_i), int(best_j)]
    visited = {int(best_i), int(best_j)}
    target_len = min(4, k)
    while len(path) < target_len:
        cur = path[-1]
        row = mat[cur]
        candidates = [j for j in np.argsort(-row) if j not in visited and row[j] > 0.0]
        if not candidates:
            break
        nxt = int(candidates[0])
        path.append(nxt)
        visited.add(nxt)
    return " → ".join(labels[i] for i in path)


def compute_entropy_bits(
    coverage_ratios: Sequence[float],
    transition_no_self: np.ndarray,
) -> float:
    cov = np.asarray(coverage_ratios, dtype=np.float64)
    total_cov = float(np.sum(cov))
    if total_cov <= 0.0:
        return 0.0
    pi = cov / total_cov
    entropy = 0.0
    k = transition_no_self.shape[0]
    for i in range(k):
        if pi[i] <= 0.0:
            continue
        for j in range(k):
            if i == j:
                continue
            p = float(transition_no_self[i, j])
            if p > 1e-12:
                entropy -= float(pi[i]) * p * math.log2(p)
    return max(0.0, float(entropy))
