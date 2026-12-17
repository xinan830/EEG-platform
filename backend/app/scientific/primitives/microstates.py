"""EEG microstate analysis engine powered by pycrostates ModKMeans."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable, Sequence

import mne
import numpy as np
from pycrostates.cluster import ModKMeans
from pycrostates.preprocessing import extract_gfp_peaks

from app.scientific.primitives.microstates_templates import (
    compute_dominant_sequence,
    compute_entropy_bits,
    extract_non_finite_intervals,
    interpolate_bad_intervals_for_filtering,
    merge_bad_intervals,
    order_data_driven_microstates,
)

MICROSTATES_ALGORITHM_VERSION = "pycrostates-modkmeans-v4"
MICROSTATES_LABEL_SEMANTICS = "data_driven_state_ids"
MICROSTATES_SMOOTHING_FACTOR = 10
MIN_CORTICAL_CHANNELS = 8
RECOMMENDED_MIN_CHANNELS = 16
MIN_CLEAN_DURATION_S = 5.0
MAX_CLUSTERING_GFP_PEAKS = 15000
MAX_GFP_TRACE_POINTS = 25000


class MicrostatesUnavailableError(ValueError):
    """Raised when cortical channels, clean duration, or GFP peaks cannot support microstates."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class MicrostateClassResult:
    index: int
    label: str
    title: str
    color_hex: str
    gev: float
    mean_duration_ms: float
    occurrence_hz: float
    coverage_ratio: float
    channel_values_uv: tuple[float, ...]


@dataclass(frozen=True)
class MicrostateSegmentRunResult:
    state: int
    start_ms: float
    end_ms: float


@dataclass(frozen=True)
class MicrostatesComputationResult:
    sfreq_effective_hz: float
    duration_ms: float
    clean_duration_s: float
    gfp_peak_count: int
    used_gfp_peak_count: int
    mean_peak_gfp_uv: float
    classes: tuple[MicrostateClassResult, ...]
    max_abs_uv: float
    segments: tuple[MicrostateSegmentRunResult, ...]
    gfp_uv: tuple[float, ...]
    gfp_step_ms: float
    transition_matrix: tuple[tuple[float, ...], ...]
    expected_transition_matrix: tuple[tuple[float, ...], ...]
    transition_matrix_with_self: tuple[tuple[float, ...], ...]
    global_gev: float
    global_mean_duration_ms: float
    transition_frequency_hz: float
    shannon_entropy_bits: float
    dominant_sequence: str
    warnings: tuple[str, ...]


def _build_rle_segments(labels: np.ndarray, sfreq_hz: float) -> tuple[MicrostateSegmentRunResult, ...]:
    if labels.size == 0:
        return ()
    ms_per_sample = 1000.0 / float(sfreq_hz)
    changes = np.flatnonzero(labels[1:] != labels[:-1]) + 1
    starts = np.concatenate(([0], changes))
    ends = np.concatenate((changes, [labels.size]))
    return tuple(
        MicrostateSegmentRunResult(
            state=int(labels[s]),
            start_ms=round(float(s) * ms_per_sample, 2),
            end_ms=round(float(e) * ms_per_sample, 2),
        )
        for s, e in zip(starts, ends, strict=True)
    )


def compute_microstates(
    values_v: np.ndarray,
    sfreq: float,
    channels: Sequence[str],
    coords_xy: np.ndarray,
    *,
    n_clusters: int = 4,
    bandpass: str = "2-20",
    min_segment_ms: float = 20.0,
    smooth_window_ms: float = 20.0,
    bad_intervals_samples: Sequence[tuple[int, int]] = (),
    random_state: int = 42,
    apply_average_reference: bool = True,
    check_cancelled: Callable[[], None] = lambda: None,
) -> MicrostatesComputationResult:
    """Run CAR + bandpass + optional resample + pycrostates ModKMeans on cortical EEG."""
    data = np.asarray(values_v, dtype=np.float64)
    if data.ndim != 2:
        raise ValueError("输入信号矩阵必须为二维 (samples, channels)")
    n_samples, n_channels = data.shape
    if n_channels != len(channels) or coords_xy.shape != (n_channels, 2):
        raise ValueError("信号通道数与电极坐标数量不一致")
    check_cancelled()
    if n_channels < MIN_CORTICAL_CHANNELS:
        raise MicrostatesUnavailableError(
            "INSUFFICIENT_CORTICAL_CHANNELS",
            f"有效皮层通道仅 {n_channels} 个，至少需要 {MIN_CORTICAL_CHANNELS} 个才能计算微状态。",
        )

    warnings: list[str] = []
    if n_channels < RECOMMENDED_MIN_CHANNELS:
        warnings.append(
            f"当前有效皮层通道为 {n_channels} 导（低于推荐 16–19 导），空间拓扑分辨率受限。"
        )

    rate = float(sfreq)
    non_finite_intervals = extract_non_finite_intervals(data)
    merged_bad = merge_bad_intervals(
        [*(tuple(item) for item in bad_intervals_samples), *non_finite_intervals],
        n_samples,
    )
    bad_sample_count = sum(e - s for s, e in merged_bad)
    clean_duration_s = max(0.0, (n_samples - bad_sample_count) / rate)
    if clean_duration_s < MIN_CLEAN_DURATION_S:
        raise MicrostatesUnavailableError(
            "INSUFFICIENT_CLEAN_DATA",
            f"剔除坏段后可用脑电仅 {clean_duration_s:.1f} 秒，至少需要 {MIN_CLEAN_DURATION_S:.0f} 秒。",
        )

    filter_ready = interpolate_bad_intervals_for_filtering(data, merged_bad)
    info = mne.create_info(list(channels), sfreq=rate, ch_types="eeg", verbose=False)
    raw = mne.io.RawArray(filter_ready.T, info, verbose=False)
    if merged_bad:
        onsets = [s / rate for s, _ in merged_bad]
        durations = [(e - s) / rate for s, e in merged_bad]
        raw.set_annotations(
            mne.Annotations(onset=onsets, duration=durations, description=["BAD_microstate"] * len(merged_bad))
        )

    bp_lo, bp_hi = (1.0, 40.0) if bandpass == "1-40" else (2.0, 20.0)
    nyquist_guard = max(bp_lo + 1.0, rate / 2.0 - 1.0)
    raw.filter(l_freq=bp_lo, h_freq=min(bp_hi, nyquist_guard), method="fir", phase="zero",
               skip_by_annotation=("BAD_microstate",), verbose=False)
    check_cancelled()

    if rate > 250.0:
        raw.resample(250.0, verbose=False)
        check_cancelled()
    sfreq_eff = float(raw.info["sfreq"])
    if apply_average_reference:
        raw.set_eeg_reference("average", projection=False, verbose=False)

    min_peak_dist = max(1, int(round(0.01 * sfreq_eff)))
    check_cancelled()
    gfp_peaks = extract_gfp_peaks(
        raw, picks="eeg", min_peak_distance=min_peak_dist, reject_by_annotation=True, verbose=False
    )
    check_cancelled()
    peak_data = gfp_peaks.get_data()
    gfp_peak_count = int(peak_data.shape[1])
    if gfp_peak_count < max(50, n_clusters * 10):
        raise MicrostatesUnavailableError(
            "INSUFFICIENT_GFP_PEAKS",
            f"有效 GFP 峰值仅 {gfp_peak_count} 个，无法稳定聚类 {n_clusters} 类微状态。",
        )

    fit_input = gfp_peaks
    used_gfp_peak_count = gfp_peak_count
    if gfp_peak_count > MAX_CLUSTERING_GFP_PEAKS:
        rng = np.random.default_rng(random_state)
        chosen = np.sort(rng.choice(gfp_peak_count, size=MAX_CLUSTERING_GFP_PEAKS, replace=False))
        from pycrostates.io import ChData

        fit_input = ChData(peak_data[:, chosen], gfp_peaks.info)
        used_gfp_peak_count = MAX_CLUSTERING_GFP_PEAKS

    modk = ModKMeans(
        n_clusters=n_clusters,
        n_init=20,
        max_iter=500,
        tol=1e-6,
        random_state=random_state,
    )
    check_cancelled()
    modk.fit(fit_input, picks="eeg", reject_by_annotation=True, n_jobs=1, verbose=False)
    check_cancelled()

    centers = modk.cluster_centers_
    # Fit may use a deterministic GFP-peak subset for bounded runtime, but
    # state IDs must be ordered against the full accepted GFP-peak population.
    # Otherwise displayed full-recording GEV and the MS1...MSK ordering can
    # disagree solely because of sampling noise.
    dots = np.abs(centers @ peak_data)
    winners = np.argmax(dots, axis=0)
    gfp_sq = np.sum(peak_data ** 2, axis=0)
    total_gfp_sq = max(float(np.sum(gfp_sq)), 1e-24)
    cluster_gevs = np.zeros(n_clusters, dtype=np.float64)
    for k_idx in range(n_clusters):
        mask = winners == k_idx
        if np.any(mask):
            corr_sq = (dots[k_idx, mask] ** 2) / np.maximum(gfp_sq[mask], 1e-24)
            cluster_gevs[k_idx] = float(np.sum(gfp_sq[mask] * corr_sq) / total_gfp_sq)

    order, invert_flags, labels_str, titles_str, colors_hex = order_data_driven_microstates(
        centers, coords_xy, cluster_gevs
    )
    modk.reorder_clusters(order=order)
    modk.invert_polarity(invert_flags)

    half_win = max(1, int(round(smooth_window_ms * 0.5 * sfreq_eff / 1000.0)))
    min_seg_samples = max(0, int(round(min_segment_ms * sfreq_eff / 1000.0)))
    segmentation = modk.predict(
        raw,
        picks="eeg",
        factor=MICROSTATES_SMOOTHING_FACTOR if smooth_window_ms > 0.0 else 0,
        half_window_size=half_win,
        min_segment_length=min_seg_samples,
        reject_edges=True,
        reject_by_annotation=True,
        verbose=False,
    )
    check_cancelled()

    params = segmentation.compute_parameters(norm_gfp=True, return_dist=False)
    check_cancelled()
    # Preserve reference offsets while matching spatial SD to peak GFP.
    mean_peak_gfp_uv = float(np.mean(np.std(peak_data, axis=0)) * 1e6)
    aligned_centers = modk.cluster_centers_

    # Exclude interpolated gaps from both numerator and denominator of GEV.
    seg_labels = np.asarray(segmentation.labels, dtype=np.int32)
    raw_eff_v = raw.get_data(picks="eeg")
    centered = raw_eff_v - raw_eff_v.mean(axis=0)
    valid = np.ones(seg_labels.size, dtype=bool)
    for start, end in merged_bad:
        valid[round(start * sfreq_eff / rate):round(end * sfreq_eff / rate)] = False
    energy = float(np.sum(centered[:, valid] ** 2))
    if energy <= 0:
        raise MicrostatesUnavailableError("NO_SPATIAL_VARIANCE", "有效数据缺少空间变化。")
    classes: list[MicrostateClassResult] = []
    max_abs_uv = 0.0
    total_gev = 0.0
    for idx in range(n_clusters):
        prefix = segmentation.cluster_names[idx]
        mean_dur_ms = float(params.get(f"{prefix}_meandurs", 0.0) or 0.0) * 1000.0
        occ_hz = float(params.get(f"{prefix}_occurrences", 0.0) or 0.0)
        cov = float(params.get(f"{prefix}_timecov", 0.0) or 0.0)
        mean_dur_ms = mean_dur_ms if math.isfinite(mean_dur_ms) else 0.0
        occ_hz = occ_hz if math.isfinite(occ_hz) else 0.0
        cov = cov if math.isfinite(cov) else 0.0

        center = aligned_centers[idx]
        spatial_std = float(np.std(center))
        if spatial_std <= 1e-12:
            raise MicrostatesUnavailableError("DEGENERATE_MAP", "微状态模板缺少空间变化。")
        unit_map = (center - center.mean()) / (spatial_std * math.sqrt(n_channels))
        projection = unit_map @ centered[:, valid & (seg_labels == idx)]
        gev = float(projection @ projection) / energy
        total_gev += gev
        ch_uv = center * (mean_peak_gfp_uv / spatial_std)
        if ch_uv.size:
            max_abs_uv = max(max_abs_uv, float(np.max(np.abs(ch_uv))))
        classes.append(
            MicrostateClassResult(
                index=idx,
                label=labels_str[idx],
                title=titles_str[idx],
                color_hex=colors_hex[idx],
                gev=gev,
                mean_duration_ms=mean_dur_ms,
                occurrence_hz=occ_hz,
                coverage_ratio=cov,
                channel_values_uv=tuple(float(v) for v in ch_uv),
            )
        )
    if max_abs_uv <= 1e-9:
        max_abs_uv = 1.0

    trans_no_self = np.nan_to_num(
        segmentation.compute_transition_matrix(stat="probability", ignore_repetitions=True),
        nan=0.0,
    )
    np.fill_diagonal(trans_no_self, 0.0)
    expected_trans = np.nan_to_num(
        segmentation.compute_expected_transition_matrix(stat="probability", ignore_repetitions=True),
        nan=0.0,
    )
    np.fill_diagonal(expected_trans, 0.0)
    trans_with_self = np.nan_to_num(
        segmentation.compute_transition_matrix(stat="probability", ignore_repetitions=False),
        nan=0.0,
    )

    segments = _build_rle_segments(seg_labels, sfreq_eff)
    valid_runs = [run for run in segments if run.state >= 0]
    global_mean_dur_ms = (
        float(np.mean([run.end_ms - run.start_ms for run in valid_runs])) if valid_runs else 0.0
    )
    switch_count = sum(
        1
        for prev_run, next_run in zip(segments[:-1], segments[1:], strict=True)
        if prev_run.state >= 0 and next_run.state >= 0 and prev_run.state != next_run.state
    )
    transition_freq_hz = switch_count / clean_duration_s if clean_duration_s > 0 else 0.0
    departures = np.bincount([
        prev.state for prev, nxt in zip(segments[:-1], segments[1:], strict=True)
        if prev.state >= 0 and nxt.state >= 0 and prev.state != nxt.state
    ], minlength=n_clusters)
    entropy_bits = compute_entropy_bits(departures, trans_no_self)
    dominant_seq = compute_dominant_sequence(trans_no_self, labels_str)

    gfp_trace_uv = np.std(raw_eff_v, axis=0) * 1e6
    stride = max(1, int(math.ceil(gfp_trace_uv.size / MAX_GFP_TRACE_POINTS)))
    gfp_sampled = gfp_trace_uv[::stride]
    gfp_step_ms = (1000.0 / sfreq_eff) * stride

    return MicrostatesComputationResult(
        sfreq_effective_hz=sfreq_eff,
        duration_ms=float(raw_eff_v.shape[1]) * 1000.0 / sfreq_eff,
        clean_duration_s=clean_duration_s,
        gfp_peak_count=gfp_peak_count,
        used_gfp_peak_count=used_gfp_peak_count,
        mean_peak_gfp_uv=mean_peak_gfp_uv,
        classes=tuple(classes),
        max_abs_uv=max_abs_uv,
        segments=segments,
        gfp_uv=tuple(round(float(v), 3) for v in gfp_sampled),
        gfp_step_ms=gfp_step_ms,
        transition_matrix=tuple(tuple(float(v) for v in row) for row in trans_no_self),
        expected_transition_matrix=tuple(tuple(float(v) for v in row) for row in expected_trans),
        transition_matrix_with_self=tuple(tuple(float(v) for v in row) for row in trans_with_self),
        global_gev=min(1.0, max(0.0, float(total_gev))),
        global_mean_duration_ms=global_mean_dur_ms,
        transition_frequency_hz=transition_freq_hz,
        shannon_entropy_bits=entropy_bits,
        dominant_sequence=dominant_seq,
        warnings=tuple(warnings),
    )
