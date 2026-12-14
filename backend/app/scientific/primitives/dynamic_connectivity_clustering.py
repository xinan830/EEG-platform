"""Euclidean KMeans state clustering, silhouette diagnostics, ARI stability, and gap-safe summaries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score

from app.scientific.primitives.connectivity import ConnectivityUnavailableError
from app.scientific.primitives.dynamic_connectivity_windows import WindowConnectivityRecord


@dataclass(frozen=True)
class StateSummaryResult:
    state_id: int
    state_label: str
    window_count: int
    occupancy: float
    run_count: int
    occurrence_per_valid_min: float
    mean_duration_s: float
    mean_strength: float
    max_strength: float
    mean_matrix: list[list[float]]


@dataclass(frozen=True)
class TransitionRowResult:
    from_state_id: int
    from_state_label: str
    outgoing_count: int
    probabilities: list[float] | None
    unavailable_reason: str | None


@dataclass(frozen=True)
class DynamicClusteringResult:
    state_labels_per_grid: list[int | None]
    states: list[StateSummaryResult]
    transitions: list[TransitionRowResult]
    silhouette_candidates: list[dict[str, float | int]]
    stability_seeds: list[int]
    ari_values: list[float]
    mean_ari: float
    min_ari: float
    excluded_constant_edge_count: int
    edge_scaling: dict[str, Any]
    valid_duration_s: float
    coverage_ratio: float


def _reconstruct_symmetric_matrix(upper_edges: np.ndarray, n_ch: int) -> np.ndarray:
    mat = np.zeros((n_ch, n_ch), dtype=np.float64)
    tri = np.triu_indices(n_ch, k=1)
    mat[tri] = upper_edges
    mat = mat + mat.T
    np.fill_diagonal(mat, 0.0)
    return mat


def _fit_kmeans(features: np.ndarray, k: int, seed: int) -> np.ndarray:
    km = KMeans(n_clusters=int(k), init="k-means++", n_init=10, max_iter=300, random_state=int(seed))
    return np.asarray(km.fit_predict(features), dtype=np.int64)


def cluster_connectivity_states(
    records: Sequence[WindowConnectivityRecord],
    n_channels: int,
    *,
    state_count: int = 4,
    standardize_edges: bool = False,
    random_seed: int = 42,
    effective_step_s: float = 5.0,
    effective_window_s: float = 10.0,
    repeat_count: int = 5,
    check_cancelled: Callable[[], None] = lambda: None,
) -> DynamicClusteringResult:
    """Cluster valid upper-triangle connectivity vectors and compute gap-safe summaries."""
    valid_indices = [i for i, rec in enumerate(records) if rec.available and rec.upper_edges is not None]
    n_valid = len(valid_indices)
    if n_valid < state_count:
        raise ConnectivityUnavailableError(
            "INSUFFICIENT_VALID_WINDOWS",
            f"有效连接窗口仅 {n_valid} 个，少于请求状态数 {state_count}。",
        )

    raw_features = np.vstack([records[i].upper_edges for i in valid_indices])  # type: ignore[misc]
    edge_means = np.mean(raw_features, axis=0)
    stds = np.std(raw_features, axis=0)
    non_const = stds > 1e-12
    excluded_const = int(np.count_nonzero(~non_const))
    if int(np.count_nonzero(non_const)) < 2:
        raise ConnectivityUnavailableError(
            "INSUFFICIENT_FEATURE_VARIANCE",
            "有效连接边中非常量特征不足 2 条，无法稳定聚类。",
        )

    if standardize_edges:
        fit_features = (raw_features[:, non_const] - edge_means[non_const]) / stds[non_const]
    else:
        fit_features = raw_features

    edge_scaling: dict[str, Any] = {
        "applied": bool(standardize_edges),
        "upper_triangle_order": "row_major_k1",
        "total_edges": int(raw_features.shape[1]),
        "excluded_constant_edges": excluded_const,
        "constant_threshold_std": 1e-12,
        "excluded_edge_indices": [int(i) for i in np.flatnonzero(~non_const)],
        "means": [float(v) for v in edge_means] if standardize_edges else None,
        "stds": [float(v) for v in stds] if standardize_edges else None,
    }

    distinct_rows = np.unique(fit_features, axis=0).shape[0]
    if distinct_rows < state_count:
        raise ConnectivityUnavailableError(
            "INSUFFICIENT_DISTINCT_WINDOWS",
            f"不同连接模式仅 {distinct_rows} 种，少于请求状态数 {state_count}。",
        )

    check_cancelled()
    primary_raw_labels = _fit_kmeans(fit_features, state_count, random_seed)
    if np.unique(primary_raw_labels).size != state_count:
        raise ConnectivityUnavailableError(
            "DEGENERATE_STATE_CLUSTERS",
            "聚类未能形成请求数量的非空状态，请减少状态数或调整分析区间。",
        )

    # Order states deterministically by descending occupancy then ascending mean strength
    order_stats: list[tuple[int, float, int]] = []
    for cid in range(state_count):
        mask = primary_raw_labels == cid
        cnt = int(np.count_nonzero(mask))
        strength = float(np.mean(raw_features[mask])) if cnt > 0 else 0.0
        order_stats.append((-cnt, strength, cid))
    order_stats.sort()
    remap = {old_cid: new_idx + 1 for new_idx, (_, _, old_cid) in enumerate(order_stats)}
    primary_labels = np.asarray([remap[int(c)] for c in primary_raw_labels], dtype=np.int64)

    grid_labels: list[int | None] = [None] * len(records)
    for pos, label in zip(valid_indices, primary_labels, strict=True):
        grid_labels[pos] = int(label)

    # Gap-safe contiguous run lengths and adjacent-valid transitions
    run_lengths: dict[int, list[int]] = {s: [] for s in range(1, state_count + 1)}
    cur_state: int | None = None
    cur_len = 0
    for lbl in grid_labels:
        if lbl is None:
            if cur_state is not None:
                run_lengths[cur_state].append(cur_len)
                cur_state, cur_len = None, 0
        elif lbl == cur_state:
            cur_len += 1
        else:
            if cur_state is not None:
                run_lengths[cur_state].append(cur_len)
            cur_state, cur_len = lbl, 1
    if cur_state is not None:
        run_lengths[cur_state].append(cur_len)

    valid_duration_s = float(n_valid * effective_step_s) if n_valid > 0 else 0.0
    valid_minutes = valid_duration_s / 60.0 if valid_duration_s > 0.0 else 0.0
    coverage_ratio = float(n_valid / len(records)) if records else 0.0

    states: list[StateSummaryResult] = []
    for sid in range(1, state_count + 1):
        mask = primary_labels == sid
        w_cnt = int(np.count_nonzero(mask))
        mean_edges = np.mean(raw_features[mask], axis=0)
        mean_mat = _reconstruct_symmetric_matrix(mean_edges, n_channels)
        runs = run_lengths[sid]
        mean_dur = float(np.mean(runs) * effective_step_s) if runs else 0.0
        occ_rate = float(len(runs) / valid_minutes) if valid_minutes > 0.0 else 0.0
        states.append(StateSummaryResult(
            state_id=sid,
            state_label=f"State {sid}",
            window_count=w_cnt,
            occupancy=float(w_cnt / n_valid),
            run_count=len(runs),
            occurrence_per_valid_min=occ_rate,
            mean_duration_s=mean_dur,
            mean_strength=float(np.mean(mean_edges)),
            max_strength=float(np.max(mean_edges)),
            mean_matrix=[[float(v) for v in row] for row in mean_mat],
        ))

    trans_counts = np.zeros((state_count, state_count), dtype=np.int64)
    for i in range(len(grid_labels) - 1):
        a, b = grid_labels[i], grid_labels[i + 1]
        if a is not None and b is not None:
            trans_counts[a - 1, b - 1] += 1

    transitions: list[TransitionRowResult] = []
    for sid in range(1, state_count + 1):
        row = trans_counts[sid - 1]
        out_cnt = int(np.sum(row))
        if out_cnt == 0:
            transitions.append(TransitionRowResult(
                sid, f"State {sid}", 0, None, "NO_OUTGOING_TRANSITIONS",
            ))
        else:
            transitions.append(TransitionRowResult(
                sid, f"State {sid}", out_cnt, [float(v / out_cnt) for v in row], None,
            ))

    # Candidate-K silhouette diagnostics (max 1,000 deterministic sample; never overrides requested K)
    max_k = min(8, n_valid - 1)
    silhouette_candidates: list[dict[str, float | int]] = []
    if max_k >= 2 and distinct_rows >= 2:
        if n_valid > 1000:
            rng = np.random.default_rng(int(random_seed) + 10_000)
            samp_idx = np.sort(rng.choice(n_valid, size=1000, replace=False))
            sil_X = fit_features[samp_idx]
        else:
            sil_X = fit_features
        sil_distinct = np.unique(sil_X, axis=0).shape[0]
        for cand_k in range(2, min(max_k, sil_distinct) + 1):
            check_cancelled()
            cand_labels = _fit_kmeans(sil_X, cand_k, random_seed + cand_k)
            n_labels = int(np.unique(cand_labels).size)
            if n_labels < 2 or n_labels >= sil_X.shape[0]:
                continue
            score = float(silhouette_score(sil_X, cand_labels, metric="euclidean"))
            silhouette_candidates.append({
                "state_count": int(cand_k),
                "silhouette_score": score,
                "sample_size": int(sil_X.shape[0]),
            })

    # Five-fit ARI stability against primary partition
    stability_seeds = [int(random_seed) + 101 * (i + 1) for i in range(int(repeat_count))]
    ari_values: list[float] = []
    for s in stability_seeds:
        check_cancelled()
        alt = _fit_kmeans(fit_features, state_count, s)
        ari_values.append(float(adjusted_rand_score(primary_labels, alt)))

    return DynamicClusteringResult(
        state_labels_per_grid=grid_labels,
        states=states,
        transitions=transitions,
        silhouette_candidates=silhouette_candidates,
        stability_seeds=stability_seeds,
        ari_values=ari_values,
        mean_ari=float(np.mean(ari_values)),
        min_ari=float(np.min(ari_values)),
        excluded_constant_edge_count=excluded_const,
        edge_scaling=edge_scaling,
        valid_duration_s=valid_duration_s,
        coverage_ratio=coverage_ratio,
    )
