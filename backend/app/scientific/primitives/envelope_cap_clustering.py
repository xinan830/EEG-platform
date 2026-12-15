"""KMeans clustering, geometry-gated topomaps, and gap-safe summaries for exploratory envelope CAP."""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import nullcontext
from typing import Any, Callable, ContextManager

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, silhouette_score

from .envelope_features import EnvelopeCapUnavailableError, EnvelopeFeatureSet
from .envelope_cap_topomap import (
    TopomapGeometryContext,
    prepare_envelope_topomap_geometry,
    render_envelope_state_topomap,
)


@dataclass(frozen=True)
class EnvelopeCapStateResult:
    state_id: int
    state_label: str
    bin_count: int
    occupancy: float
    run_count: int
    occurrence_per_valid_min: float
    mean_duration_s: float
    mean_envelope_uv: float
    max_envelope_uv: float
    pattern_uv: list[float]
    pattern_z: list[float | None]
    topomap: dict[str, Any]


@dataclass(frozen=True)
class EnvelopeCapTransitionResult:
    from_state_id: int
    from_state_label: str
    outgoing_count: int
    probabilities: list[float] | None
    unavailable_reason: str | None


@dataclass(frozen=True)
class EnvelopeCapClusteringResult:
    state_labels_per_bin: list[int | None]
    bin_available_after_selection: list[bool]
    bin_reasons_after_selection: list[str | None]
    states: list[EnvelopeCapStateResult]
    transitions: list[EnvelopeCapTransitionResult]
    silhouette_candidates: list[dict[str, float | int]]
    stability_seeds: list[int]
    ari_values: list[float]
    mean_ari: float
    min_ari: float
    excluded_constant_channel_count: int
    channel_scaling: dict[str, Any]
    gfp_threshold_uv: float | None
    valid_duration_s: float
    coverage_ratio: float
    topomap_available: bool
    topomap_unavailable_reason: str | None


def _fit_kmeans(features: np.ndarray, k: int, seed: int) -> np.ndarray:
    km = KMeans(n_clusters=int(k), init="k-means++", n_init=10, max_iter=300, random_state=int(seed))
    return np.asarray(km.fit_predict(features), dtype=np.int64)


def cluster_envelope_cap(
    feature_set: EnvelopeFeatureSet,
    *,
    state_count: int = 4,
    standardize_mode: str = "channel_zscore",
    frame_selection_mode: str = "all_valid",
    gfp_quantile: float = 0.80,
    random_seed: int = 42,
    effective_bin_s: float = 0.1,
    repeat_count: int = 5,
    topomap_geometry: TopomapGeometryContext | None = None,
    check_cancelled: Callable[[], None] = lambda: None,
    batch_chunk_lease: Callable[[], ContextManager[object]] = nullcontext,
) -> EnvelopeCapClusteringResult:
    """Cluster valid envelope bins into CAP 1..K with gap-safe summaries and stability diagnostics."""
    check_cancelled()
    n_bins = len(feature_set.bins)
    avail = [b.available for b in feature_set.bins]
    reasons = [b.unavailable_reason for b in feature_set.bins]

    gfp_threshold: float | None = None
    if frame_selection_mode == "gfp_quantile":
        valid_gfps = [float(b.gfp_uv) for b in feature_set.bins if b.available and b.gfp_uv is not None]
        if len(valid_gfps) < state_count:
            raise EnvelopeCapUnavailableError("INSUFFICIENT_VALID_BINS", f"有效包络分箱仅 {len(valid_gfps)} 个，少于请求状态数 {state_count}。")
        gfp_threshold = float(np.quantile(np.asarray(valid_gfps, dtype=np.float64), float(gfp_quantile)))
        for i, b in enumerate(feature_set.bins):
            if avail[i] and (b.gfp_uv is None or float(b.gfp_uv) < gfp_threshold):
                avail[i] = False
                reasons[i] = "BELOW_GFP_THRESHOLD"

    valid_indices = [i for i, ok in enumerate(avail) if ok]
    n_valid = len(valid_indices)
    if n_valid < state_count:
        raise EnvelopeCapUnavailableError("INSUFFICIENT_VALID_BINS", f"有效包络分箱仅 {n_valid} 个，少于请求状态数 {state_count}。")

    raw_uv = feature_set.bin_features_uv[valid_indices, :]
    ch_means = np.mean(raw_uv, axis=0)
    ch_stds = np.std(raw_uv, axis=0)
    non_const = ch_stds > 1e-12
    excluded_const = int(np.count_nonzero(~non_const))
    if int(np.count_nonzero(non_const)) < 2:
        raise EnvelopeCapUnavailableError("INSUFFICIENT_FEATURE_VARIANCE", "有效通道中非常量包络特征不足 2 个，无法稳定聚类。")

    # Descriptive z patterns use the same selected-bin basis in both fit modes.
    z_matrix = np.full_like(raw_uv, np.nan)
    z_matrix[:, non_const] = (raw_uv[:, non_const] - ch_means[non_const]) / ch_stds[non_const]
    fit_features = z_matrix[:, non_const] if standardize_mode == "channel_zscore" else raw_uv[:, non_const]

    distinct_rows = np.unique(fit_features, axis=0).shape[0]
    if distinct_rows < state_count:
        raise EnvelopeCapUnavailableError("INSUFFICIENT_DISTINCT_BINS", f"不同包络空间模式仅 {distinct_rows} 种，少于请求状态数 {state_count}。")

    def fit(features: np.ndarray, k: int, seed: int) -> np.ndarray:
        with batch_chunk_lease():
            check_cancelled()
            labels = _fit_kmeans(features, k, seed)
            check_cancelled()
        return labels

    primary_raw = fit(fit_features, state_count, random_seed)
    if int(np.unique(primary_raw).size) < state_count:
        raise EnvelopeCapUnavailableError("DEGENERATE_STATE_CLUSTERS", "聚类产生了空状态簇，请减少状态数或延长分析区间。")

    def state_order(cid: int) -> tuple:
        members = np.flatnonzero(primary_raw == cid)
        pattern = np.mean(raw_uv[members], axis=0)
        return (-int(members.size), float(np.mean(raw_uv[members])), tuple(pattern), int(members[0]))

    ordered_ids = sorted(range(state_count), key=state_order)
    remap = {old_cid: new_idx + 1 for new_idx, old_cid in enumerate(ordered_ids)}
    primary_labels = np.asarray([remap[int(c)] for c in primary_raw], dtype=np.int64)

    grid_labels: list[int | None] = [None] * n_bins
    for pos, lbl in zip(valid_indices, primary_labels, strict=True):
        grid_labels[pos] = int(lbl)

    run_lengths: dict[int, list[int]] = {s: [] for s in range(1, state_count + 1)}
    cur_s: int | None = None
    cur_len = 0
    for lbl in grid_labels:
        if lbl is None:
            if cur_s is not None:
                run_lengths[cur_s].append(cur_len)
                cur_s, cur_len = None, 0
        elif lbl == cur_s:
            cur_len += 1
        else:
            if cur_s is not None:
                run_lengths[cur_s].append(cur_len)
            cur_s, cur_len = lbl, 1
    if cur_s is not None:
        run_lengths[cur_s].append(cur_len)

    valid_dur_s = float(n_valid * effective_bin_s)
    valid_min = valid_dur_s / 60.0 if valid_dur_s > 0.0 else 0.0
    coverage = float(n_valid / n_bins) if n_bins else 0.0
    geom = topomap_geometry or TopomapGeometryContext(False, "未提供电极空间几何。", (), (), (), None, None, None, None, 0.0)

    states: list[EnvelopeCapStateResult] = []
    for sid in range(1, state_count + 1):
        mask = primary_labels == sid
        b_cnt = int(np.count_nonzero(mask))
        pat_uv = np.mean(raw_uv[mask], axis=0)
        pat_z = [float(np.mean(z_matrix[mask, c])) if non_const[c] else None for c in range(raw_uv.shape[1])]
        runs = run_lengths[sid]
        states.append(EnvelopeCapStateResult(
            state_id=sid,
            state_label=f"CAP {sid}",
            bin_count=b_cnt,
            occupancy=float(b_cnt / n_valid),
            run_count=len(runs),
            occurrence_per_valid_min=float(len(runs) / valid_min) if valid_min > 0.0 else 0.0,
            mean_duration_s=float(np.mean(runs) * effective_bin_s) if runs else 0.0,
            mean_envelope_uv=float(np.mean(pat_uv)),
            max_envelope_uv=float(np.max(pat_uv)),
            pattern_uv=[float(v) for v in pat_uv],
            pattern_z=pat_z,
            topomap=render_envelope_state_topomap(geom, pat_uv),
        ))

    trans_counts = np.zeros((state_count, state_count), dtype=np.int64)
    for i in range(n_bins - 1):
        a, b = grid_labels[i], grid_labels[i + 1]
        if a is not None and b is not None:
            trans_counts[a - 1, b - 1] += 1
    transitions = [
        EnvelopeCapTransitionResult(sid, f"CAP {sid}", 0, None, "NO_OUTGOING_TRANSITIONS")
        if int(np.sum(trans_counts[sid - 1])) == 0 else
        EnvelopeCapTransitionResult(
            sid, f"CAP {sid}", int(np.sum(trans_counts[sid - 1])),
            [float(v / np.sum(trans_counts[sid - 1])) for v in trans_counts[sid - 1]], None,
        )
        for sid in range(1, state_count + 1)
    ]

    max_k = min(8, n_valid - 1)
    silhouette_candidates: list[dict[str, float | int]] = []
    if max_k >= 2 and distinct_rows >= 2:
        if n_valid > 1000:
            rng = np.random.default_rng(int(random_seed) + 10_000)
            sil_X = fit_features[np.sort(rng.choice(n_valid, size=1000, replace=False))]
        else:
            sil_X = fit_features
        sil_distinct = np.unique(sil_X, axis=0).shape[0]
        for cand_k in range(2, min(max_k, sil_distinct) + 1):
            check_cancelled()
            cand_labels = fit(sil_X, cand_k, random_seed + cand_k)
            n_lbl = int(np.unique(cand_labels).size)
            if n_lbl < 2 or n_lbl >= sil_X.shape[0]:
                continue
            with batch_chunk_lease():
                check_cancelled()
                score = float(silhouette_score(sil_X, cand_labels, metric="euclidean"))
                check_cancelled()
            silhouette_candidates.append({
                "state_count": int(cand_k),
                "silhouette_score": score,
                "sample_size": int(sil_X.shape[0]),
            })

    seeds = [int(random_seed) + 101 * (i + 1) for i in range(int(repeat_count))]
    ari_values = []
    for seed in seeds:
        labels = fit(fit_features, state_count, seed)
        ari_values.append(float(adjusted_rand_score(primary_labels, labels)))
    check_cancelled()
    channel_scaling = {
        "standardize_mode": standardize_mode,
        "total_channels": int(raw_uv.shape[1]),
        "excluded_constant_channels": excluded_const,
        "constant_threshold_std": 1e-12,
        "excluded_channel_indices": [int(i) for i in np.flatnonzero(~non_const)],
        "means_uv": [float(v) for v in ch_means],
        "stds_uv": [float(v) for v in ch_stds],
        "z_pattern_basis": "selected_valid_bins",
    }
    return EnvelopeCapClusteringResult(
        state_labels_per_bin=grid_labels,
        bin_available_after_selection=avail,
        bin_reasons_after_selection=reasons,
        states=states,
        transitions=transitions,
        silhouette_candidates=silhouette_candidates,
        stability_seeds=seeds,
        ari_values=ari_values,
        mean_ari=float(np.mean(ari_values)),
        min_ari=float(np.min(ari_values)),
        excluded_constant_channel_count=excluded_const,
        channel_scaling=channel_scaling,
        gfp_threshold_uv=gfp_threshold,
        valid_duration_s=valid_dur_s,
        coverage_ratio=coverage,
        topomap_available=geom.available,
        topomap_unavailable_reason=geom.unavailable_reason,
    )
