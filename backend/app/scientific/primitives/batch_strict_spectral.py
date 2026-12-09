"""Chunked vectorized strict-policy Welch spectrum and quality estimation."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

import numpy as np

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from .annotated_spectral import _evaluate_segments_batch
from .batch_welch import build_welch_window_segments
from .spectral import default_scientific_workers


@dataclass(frozen=True, slots=True)
class BatchStrictSpectra:
    """Chunk-level strict-policy PSDs and per-window quality metadata."""

    freqs: np.ndarray
    psd: np.ndarray
    signal_quality: np.ndarray
    clean_epochs: np.ndarray
    total_epochs: np.ndarray
    gate_failed: list[str | None]
    rejected_reasons: list[tuple[str, ...]]
    non_finite_samples: np.ndarray
    seg_gap_detected: np.ndarray
    ev_peak_uv: np.ndarray


def _segment_reasons(
    all_finite: bool, amp_bad: bool, flatline: bool, clipping: bool,
) -> tuple[str, ...]:
    if not all_finite:
        return ("non_finite",)
    reasons: list[str] = []
    if amp_bad:
        reasons.append("amplitude_threshold")
    if flatline:
        reasons.append("flatline")
    if clipping:
        reasons.append("clipping")
    return tuple(reasons)


def estimate_strict_spectra_batch(
    data: np.ndarray,
    sfreq: float,
    frame_bounds: Sequence[tuple[int, int]],
    *,
    low_hz: float,
    high_hz: float,
    workers: int | None = None,
    chunk_windows: int = 512,
    check_cancelled: Callable[[], None] | None = None,
) -> Iterator[tuple[int, int, BatchStrictSpectra]]:
    """Yield chunked strict-policy PSD estimates matching estimate_welch_psd."""
    values = np.asarray(data, dtype=np.float64)
    if values.ndim != 2 or not values.shape[1]:
        raise ValueError("Strict spectrum requires samples by channels")
    if not frame_bounds:
        return

    n_samples, n_channels = values.shape
    segment_samples = int(round(float(ANALYSIS_CONTRACT["welch_segment_s"]) * sfreq))
    overlap = float(ANALYSIS_CONTRACT["welch_segment_overlap"])
    step = max(1, int(round(segment_samples * (1.0 - overlap))))
    artifact_peak_uv = float(ANALYSIS_CONTRACT["artifact_peak_uv"])
    flatline_ptp_uv = float(ANALYSIS_CONTRACT["flatline_peak_to_peak_uv"])
    min_clean_ratio = float(ANALYSIS_CONTRACT["minimum_clean_epoch_ratio"])
    resolved_workers = default_scientific_workers() if workers is None else max(1, int(workers))
    chunk_size = max(1, int(chunk_windows))

    for chunk_start in range(0, len(frame_bounds), chunk_size):
        if check_cancelled is not None:
            check_cancelled()
        chunk_stop = min(len(frame_bounds), chunk_start + chunk_size)
        chunk_bounds = frame_bounds[chunk_start:chunk_stop]
        yield (
            chunk_start,
            chunk_stop,
            _evaluate_strict_chunk(
                values,
                n_samples=n_samples,
                n_channels=n_channels,
                sfreq=sfreq,
                chunk_bounds=chunk_bounds,
                segment_samples=segment_samples,
                step=step,
                low_hz=low_hz,
                high_hz=high_hz,
                artifact_peak_uv=artifact_peak_uv,
                flatline_ptp_uv=flatline_ptp_uv,
                min_clean_ratio=min_clean_ratio,
                workers=resolved_workers,
            ),
        )


def _evaluate_strict_chunk(
    values: np.ndarray,
    *,
    n_samples: int,
    n_channels: int,
    sfreq: float,
    chunk_bounds: Sequence[tuple[int, int]],
    segment_samples: int,
    step: int,
    low_hz: float,
    high_hz: float,
    artifact_peak_uv: float,
    flatline_ptp_uv: float,
    min_clean_ratio: float,
    workers: int,
) -> BatchStrictSpectra:
    window_starts, unique_starts, start_to_idx, unique_segments = build_welch_window_segments(
        values, chunk_bounds, segment_samples, step, policy_name="Strict spectrum",
    )

    (
        freqs, band_psd, seg_all_finite, seg_peak_uv, seg_amp_bad,
        seg_flatline, seg_clipping, seg_clean, _seg_min, _seg_max,
    ) = _evaluate_segments_batch(
        unique_segments, sfreq, low_hz, high_hz, artifact_peak_uv, flatline_ptp_uv, workers=workers,
    )

    seg_strict_finite = seg_all_finite.all(axis=1)
    seg_strict_clean = seg_clean.all(axis=1)
    seg_strict_amp = np.any(seg_amp_bad, axis=1)
    seg_strict_flat = np.any(seg_flatline, axis=1)
    seg_strict_clip = np.any(seg_clipping, axis=1)
    seg_strict_peak = np.where(seg_strict_finite, np.max(seg_peak_uv, axis=1), np.nan)
    seg_reason_tuples = [
        () if seg_strict_clean[i] else _segment_reasons(
            bool(seg_strict_finite[i]), bool(seg_strict_amp[i]), bool(seg_strict_flat[i]), bool(seg_strict_clip[i]),
        )
        for i in range(len(unique_starts))
    ]

    w_count = len(chunk_bounds)
    f_count = freqs.size
    psd = np.full((w_count, n_channels, f_count), np.nan, dtype=np.float64)
    signal_quality = np.zeros(w_count, dtype=np.float64)
    clean_epochs = np.zeros(w_count, dtype=int)
    total_epochs = np.asarray([len(starts) for starts in window_starts], dtype=int)
    gate_failed: list[str | None] = [None] * w_count
    rejected_reasons: list[tuple[str, ...]] = [() for _ in range(w_count)]
    non_finite_samples = np.zeros(w_count, dtype=int)
    seg_gap_detected = np.zeros(w_count, dtype=bool)
    ev_peak_uv = np.full(w_count, np.nan, dtype=np.float64)

    by_seg_count: dict[int, list[int]] = {}
    mapped_indices: list[list[int]] = []
    for w_idx, starts in enumerate(window_starts):
        indices = [start_to_idx[pos] for pos in starts]
        mapped_indices.append(indices)
        by_seg_count.setdefault(len(indices), []).append(w_idx)

    for group_rows in by_seg_count.values():
        row_arr = np.asarray(group_rows, dtype=int)
        seg_idx = np.asarray([mapped_indices[w_idx] for w_idx in group_rows], dtype=int)
        g_clean = seg_strict_clean[seg_idx]
        g_clean_cnt = np.sum(g_clean, axis=1)
        g_total = seg_idx.shape[1]
        g_ratio = g_clean_cnt.astype(np.float64) / g_total
        g_pass = (g_clean_cnt > 0) & (g_ratio >= min_clean_ratio)

        g_psd = np.full((len(group_rows), n_channels, f_count), np.nan, dtype=np.float64)
        all_clean = g_clean_cnt == g_total
        if np.any(all_clean):
            g_psd[all_clean] = np.maximum(np.mean(band_psd[seg_idx[all_clean]], axis=1), 1e-20)
        partial_pass = g_pass & ~all_clean
        for pos in np.flatnonzero(partial_pass):
            g_psd[pos] = np.maximum(np.mean(band_psd[seg_idx[pos][g_clean[pos]]], axis=0), 1e-20)
        psd[row_arr] = g_psd
        clean_epochs[row_arr] = g_clean_cnt
        signal_quality[row_arr] = g_ratio

        g_fin = seg_strict_finite[seg_idx]
        seg_gap_detected[row_arr] = np.any(~g_fin, axis=1)
        masked_peaks = np.where(g_fin, seg_strict_peak[seg_idx], -np.inf)
        g_ev_peak = np.max(masked_peaks, axis=1)
        ev_peak_uv[row_arr] = np.where(np.isfinite(g_ev_peak), g_ev_peak, np.nan)

        for pos, w_idx in enumerate(group_rows):
            if not g_pass[pos]:
                gate_failed[w_idx] = "low_quality"
            if int(g_clean_cnt[pos]) != g_total or seg_gap_detected[w_idx]:
                reasons: list[str] = []
                for s_i in mapped_indices[w_idx]:
                    for r in seg_reason_tuples[s_i]:
                        if r not in reasons:
                            reasons.append(r)
                rejected_reasons[w_idx] = tuple(reasons)
            start_s_idx, end_s_idx = chunk_bounds[w_idx]
            tiled = window_starts[w_idx][-1] + segment_samples == end_s_idx and bool(g_fin[pos].all())
            if not tiled:
                win_fin = np.isfinite(values[start_s_idx:end_s_idx]).all(axis=1)
                non_finite_samples[w_idx] = int(np.count_nonzero(~win_fin))

    return BatchStrictSpectra(
        freqs=freqs,
        psd=psd,
        signal_quality=signal_quality,
        clean_epochs=clean_epochs,
        total_epochs=total_epochs,
        gate_failed=gate_failed,
        rejected_reasons=rejected_reasons,
        non_finite_samples=non_finite_samples,
        seg_gap_detected=seg_gap_detected,
        ev_peak_uv=ev_peak_uv,
    )
