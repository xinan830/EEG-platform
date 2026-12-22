"""Deterministic stratified clean-window sampling for long-recording Extended Infomax ICA fitting.

Pure scientific module (zero service/HTTP/persistence imports). Preserves native sampling rate,
never bridges NaN/rejected samples, guards against unrejected outlier-burst windows via MAD,
and selects reproducible centered windows across the full virtual clean timeline without RNG.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Literal

import mne
import numpy as np
from scipy import signal

IcaFitSamplingMode = Literal["stratified_default", "stratified_fast", "full"]
IcaFitSamplingStrategy = Literal["full", "stratified_default", "stratified_fast", "full_fallback_non_converged"]

ICA_FIT_SAMPLING_VERSION = "ica-fit-sampling-v1-deterministic-stratified"
ICA_FIT_SAMPLING_MODES: tuple[str, ...] = ("stratified_default", "stratified_fast", "full")
DEFAULT_BLOCK_SECONDS = 30.0
DEFAULT_TARGET_SAMPLES = 480_000  # 40 min @ 200 Hz, ~15.6 min @ 512 Hz, 8 min @ 1000 Hz
FAST_TARGET_SAMPLES = 240_000     # 20 min @ 200 Hz, ~7.8 min @ 512 Hz, 4 min @ 1000 Hz
CHANNEL_FLOOR_FACTOR = 30         # >= 30 * n_channels^2 samples for high-density montages
ICLABEL_FULL_CLEAN_SCORING_MAX_SAMPLES = 1_500_000


@dataclass(frozen=True)
class IcaFitSamplingPlan:
    """Immutable, strictly non-overlapping sample intervals selected for ICA fitting."""

    requested_mode: str
    strategy: IcaFitSamplingStrategy
    subsampled: bool
    intervals: tuple[tuple[int, int], ...]
    fit_sample_count: int
    total_clean_sample_count: int
    block_seconds: float
    intervals_sha256: str


def _contiguous_true_spans(mask: np.ndarray) -> list[tuple[int, int]]:
    if mask.size == 0 or not np.any(mask):
        return []
    padded = np.concatenate(([False], mask, [False]))
    changes = np.diff(padded.astype(np.int8))
    return [
        (int(s), int(e))
        for s, e in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1), strict=True)
        if int(e) > int(s)
    ]


def _hash_intervals(intervals: tuple[tuple[int, int], ...]) -> str:
    payload = json.dumps([[int(s), int(e)] for s, e in intervals], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _merge_adjacent(intervals: list[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    if not intervals:
        return ()
    ordered = sorted((int(s), int(e)) for s, e in intervals if int(e) > int(s))
    if not ordered:
        return ()
    merged: list[tuple[int, int]] = [ordered[0]]
    for s, e in ordered[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return tuple(merged)


def resolve_target_fit_samples(sfreq_hz: float, n_channels: int, mode: str) -> int:
    """Return the sample budget respecting both duration cap and O(n_ch^2) channel floor."""
    norm_mode = str(mode or "stratified_default").strip().casefold()
    if norm_mode == "full":
        return 0
    if norm_mode not in {"stratified_default", "stratified_fast"}:
        raise ValueError(f"不支持的 ICA 拟合取样模式：{mode!r}")
    base_budget = DEFAULT_TARGET_SAMPLES if norm_mode == "stratified_default" else FAST_TARGET_SAMPLES
    ch = max(1, int(n_channels))
    return max(base_budget, CHANNEL_FLOOR_FACTOR * ch * ch)


def _map_virtual_range_to_spans(
    spans: list[tuple[int, int]], span_offsets: list[int], v_start: int, v_end: int,
) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for (s, e), off in zip(spans, span_offsets, strict=True):
        sp_end = off + (e - s)
        if sp_end <= v_start:
            continue
        if off >= v_end:
            break
        lo, hi = max(v_start, off), min(v_end, sp_end)
        if hi > lo:
            out.append((s + (lo - off), s + (hi - off)))
    return out


def build_ica_fit_sampling_plan(
    valid_rows: np.ndarray,
    sfreq_hz: float,
    n_channels: int,
    *,
    mode: str = "stratified_default",
    block_seconds: float = DEFAULT_BLOCK_SECONDS,
) -> IcaFitSamplingPlan:
    """Deterministically select centered clean windows spanning the full valid recording."""
    norm_mode = str(mode or "stratified_default").strip().casefold()
    if norm_mode not in ICA_FIT_SAMPLING_MODES:
        raise ValueError(f"不支持的 ICA 拟合取样模式：{mode!r}")
    rate = float(sfreq_hz)
    if not np.isfinite(rate) or rate <= 0.0:
        raise ValueError("采样率必须为有限正数")
    mask = np.asarray(valid_rows, dtype=np.bool_)
    if mask.ndim != 1:
        raise ValueError("valid_rows 必须是一维布尔数组")

    spans = _contiguous_true_spans(mask)
    total_clean = sum(e - s for s, e in spans)
    target = resolve_target_fit_samples(rate, n_channels, norm_mode)

    if norm_mode == "full" or target <= 0 or total_clean <= target:
        intervals = tuple(spans)
        return IcaFitSamplingPlan(
            requested_mode=norm_mode, strategy="full", subsampled=False, intervals=intervals,
            fit_sample_count=total_clean, total_clean_sample_count=total_clean,
            block_seconds=float(block_seconds), intervals_sha256=_hash_intervals(intervals),
        )

    block_n = max(1, int(round(float(block_seconds) * rate)))
    n_blocks = max(1, int(round(target / float(block_n))))
    if n_blocks >= total_clean:
        intervals = tuple(spans)
        return IcaFitSamplingPlan(
            requested_mode=norm_mode, strategy="full", subsampled=False, intervals=intervals,
            fit_sample_count=total_clean, total_clean_sample_count=total_clean,
            block_seconds=float(block_seconds), intervals_sha256=_hash_intervals(intervals),
        )

    span_offsets: list[int] = []
    acc = 0
    for s, e in spans:
        span_offsets.append(acc)
        acc += e - s

    raw_selected: list[tuple[int, int]] = []
    for k in range(n_blocks):
        st_lo = (k * total_clean) // n_blocks
        st_hi = ((k + 1) * total_clean) // n_blocks
        st_len = st_hi - st_lo
        if st_len <= 0:
            continue
        win_len = min(block_n, st_len)
        v_start = st_lo + (st_len - win_len) // 2
        raw_selected.extend(_map_virtual_range_to_spans(spans, span_offsets, v_start, v_start + win_len))

    intervals = _merge_adjacent(raw_selected)
    fit_count = sum(e - s for s, e in intervals)
    if fit_count <= 0:
        intervals, fit_count = tuple(spans), total_clean
        strategy: IcaFitSamplingStrategy = "full"
        subsampled = False
    else:
        strategy = norm_mode  # type: ignore[assignment]
        subsampled = fit_count < total_clean

    return IcaFitSamplingPlan(
        requested_mode=norm_mode, strategy=strategy, subsampled=subsampled, intervals=intervals,
        fit_sample_count=fit_count, total_clean_sample_count=total_clean,
        block_seconds=float(block_seconds), intervals_sha256=_hash_intervals(intervals),
    )


def _filter_outlier_intervals(
    fit_source: np.ndarray, intervals: tuple[tuple[int, int], ...],
) -> tuple[tuple[tuple[int, int], ...], int]:
    """Deterministically drop extreme high-RMS burst intervals (> median + 5*MAD, max 20%)."""
    if len(intervals) < 8:
        return intervals, 0
    rms_list: list[float] = []
    for s, e in intervals:
        seg = fit_source[s:e]
        finite = seg[np.all(np.isfinite(seg), axis=1)]
        if finite.size == 0:
            rms_list.append(0.0)
            continue
        centered = finite - np.mean(finite, axis=0, keepdims=True)
        rms_list.append(float(np.sqrt(np.mean(centered * centered))))
    rms_arr = np.asarray(rms_list, dtype=np.float64)
    med = float(np.median(rms_arr))
    mad = float(np.median(np.abs(rms_arr - med))) * 1.4826
    if not (np.isfinite(med) and np.isfinite(mad) and mad > 0.0):
        return intervals, 0
    upper = med + 5.0 * mad
    outlier_idxs = [i for i, v in enumerate(rms_arr) if v > upper]
    if not outlier_idxs:
        return intervals, 0
    max_drop = max(0, min(int(len(intervals) * 0.2), len(intervals) - 4))
    if max_drop <= 0:
        return intervals, 0
    # Drop the highest-RMS outliers first so removal is strictly deterministic.
    to_drop = set(sorted(outlier_idxs, key=lambda i: (-rms_arr[i], i))[:max_drop])
    kept = tuple(iv for i, iv in enumerate(intervals) if i not in to_drop)
    return kept, len(to_drop)


def slice_stratified_fit_matrix(
    fit_source: np.ndarray,
    plan: IcaFitSamplingPlan,
    *,
    highpass_if_unfiltered: bool,
    sfreq_hz: float,
    cutoff_hz: float = 1.0,
    reject_outlier_windows: bool = True,
) -> tuple[np.ndarray, np.ndarray, int, tuple[tuple[int, int], ...]]:
    """Slice selected intervals from pre-filtered (or high-pass filtered) clean spans.

    When highpass_if_unfiltered=True, filtering happens per contiguous clean span BEFORE
    slicing intervals so sub-window boundaries never introduce filter transients.
    Returns (fit_matrix_demeaned, selected_row_mask, outliers_dropped, used_intervals).
    """
    n_rows, n_cols = fit_source.shape
    used_intervals = plan.intervals
    outliers_dropped = 0
    if plan.subsampled and reject_outlier_windows and used_intervals:
        used_intervals, outliers_dropped = _filter_outlier_intervals(fit_source, used_intervals)

    selected_mask = np.zeros(n_rows, dtype=np.bool_)
    for s, e in used_intervals:
        selected_mask[s:e] = True

    if not used_intervals:
        return np.empty((0, n_cols), dtype=np.float64), selected_mask, outliers_dropped, used_intervals

    pieces: list[np.ndarray] = []
    if highpass_if_unfiltered:
        rate = float(sfreq_hz)
        nyquist = rate / 2.0
        sos = (
            signal.butter(4, cutoff_hz, btype="highpass", fs=rate, output="sos")
            if 0.0 < cutoff_hz < nyquist else None
        )
        full_mask = np.all(np.isfinite(fit_source), axis=1)
        for sp_s, sp_e in _contiguous_true_spans(full_mask):
            chunk = fit_source[sp_s:sp_e]
            if sos is not None and (sp_e - sp_s) >= 32:
                try:
                    filtered = signal.sosfiltfilt(sos, chunk, axis=0)
                except ValueError:
                    filtered = chunk - np.mean(chunk, axis=0, keepdims=True)
            else:
                filtered = chunk - np.mean(chunk, axis=0, keepdims=True)
            for iv_s, iv_e in used_intervals:
                lo, hi = max(sp_s, iv_s), min(sp_e, iv_e)
                if hi > lo:
                    seg = filtered[lo - sp_s:hi - sp_s]
                    pieces.append(seg - np.mean(seg, axis=0, keepdims=True))
    else:
        for iv_s, iv_e in used_intervals:
            seg = fit_source[iv_s:iv_e]
            pieces.append(seg - np.mean(seg, axis=0, keepdims=True))

    return (
        (np.vstack(pieces) if pieces else np.empty((0, n_cols), dtype=np.float64)),
        selected_mask,
        outliers_dropped,
        used_intervals,
    )


def fit_ica_with_sampling_and_fallback(
    fit_input: np.ndarray,
    finite_rows: np.ndarray,
    info: mne.Info,
    *,
    sfreq_hz: float,
    highpass_if_unfiltered: bool,
    mode: str,
    n_components: int,
    random_state: int,
    max_iter: int,
    fit_fn,
):
    """Fit Extended Infomax on deterministic stratified windows, falling back to full fit if non-converged."""
    n_channels = len(info["ch_names"])
    plan = build_ica_fit_sampling_plan(finite_rows, sfreq_hz, n_channels, mode=mode)
    fit_hp, fit_row_mask, outliers_dropped, used_intervals = slice_stratified_fit_matrix(
        fit_input, plan, highpass_if_unfiltered=highpass_if_unfiltered, sfreq_hz=sfreq_hz,
    )
    raw_fit = mne.io.RawArray(np.ascontiguousarray(fit_hp.T, dtype=np.float64), info, verbose=False)
    ica, converged, n_iter = fit_fn(raw_fit, n_components=n_components, random_state=random_state, max_iter=max_iter)
    actual_strategy, intervals_sha, warnings_out = plan.strategy, plan.intervals_sha256, []
    if plan.subsampled and not converged:
        full_plan = build_ica_fit_sampling_plan(finite_rows, sfreq_hz, n_channels, mode="full")
        fit_hp, fit_row_mask, _, used_intervals = slice_stratified_fit_matrix(
            fit_input, full_plan, highpass_if_unfiltered=highpass_if_unfiltered, sfreq_hz=sfreq_hz,
            reject_outlier_windows=False,
        )
        raw_fit = mne.io.RawArray(np.ascontiguousarray(fit_hp.T, dtype=np.float64), info, verbose=False)
        ica, converged, n_iter = fit_fn(raw_fit, n_components=n_components, random_state=random_state, max_iter=max_iter)
        actual_strategy, intervals_sha = "full_fallback_non_converged", full_plan.intervals_sha256
        warnings_out.append("stratified_fit_fallback_to_full")
    elif outliers_dropped > 0:
        warnings_out.append("stratified_fit_outlier_windows_skipped")
    return ica, converged, n_iter, raw_fit, fit_hp, fit_row_mask, {
        "fit_sampling_mode": mode,
        "fit_sampling_strategy": actual_strategy,
        "fit_segment_count": len(used_intervals),
        "fit_segment_intervals_sha256": intervals_sha,
        "total_clean_duration_s": round(plan.total_clean_sample_count / float(sfreq_hz), 3),
    }, warnings_out


def build_full_clean_scoring_raw(
    fit_source: np.ndarray,
    valid_rows: np.ndarray,
    info: mne.Info,
    *,
    highpass_if_unfiltered: bool,
    sfreq_hz: float,
    max_samples: int = ICLABEL_FULL_CLEAN_SCORING_MAX_SAMPLES,
) -> mne.io.BaseRaw | None:
    """Return full-clean RawArray for ICLabel scoring when within memory bound, else None."""
    total_clean = int(np.count_nonzero(valid_rows))
    if total_clean <= 0 or total_clean > max_samples:
        return None
    full_plan = build_ica_fit_sampling_plan(valid_rows, sfreq_hz, len(info["ch_names"]), mode="full")
    mat, _, _, _ = slice_stratified_fit_matrix(
        fit_source, full_plan, highpass_if_unfiltered=highpass_if_unfiltered,
        sfreq_hz=sfreq_hz, reject_outlier_windows=False,
    )
    if mat.shape[0] == 0:
        return None
    return mne.io.RawArray(np.ascontiguousarray(mat.T, dtype=np.float64), info.copy(), verbose=False)
