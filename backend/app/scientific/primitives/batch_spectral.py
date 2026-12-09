"""Chunked vectorized Welch spectrum and quality estimation across dynamic windows."""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Callable, Iterator, Sequence
from contextlib import nullcontext
from dataclasses import dataclass

import numpy as np

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from .annotated_spectral import _clipping_mask, _evaluate_segments_batch
from .batch_welch import build_welch_window_segments
from .spectral import default_scientific_workers


@dataclass(frozen=True, slots=True)
class BatchAnnotatedSpectra:
    """Chunk-level numerical PSDs and per-window/per-channel quality arrays."""

    freqs: np.ndarray
    psd: np.ndarray
    clean_counts: np.ndarray
    accepted_counts: np.ndarray
    total_segments: np.ndarray
    valid_channels: np.ndarray
    non_finite_counts: np.ndarray
    win_peak_uv: np.ndarray
    ev_peak_uv: np.ndarray
    seg_gap_detected: np.ndarray
    full_gap_detected: np.ndarray
    channel_reasons: list[list[list[str]]]


def estimate_annotated_spectra_batch(
    data: np.ndarray,
    sfreq: float,
    frame_bounds: Sequence[tuple[int, int]],
    *,
    low_hz: float,
    high_hz: float,
    workers: int | None = None,
    chunk_windows: int = 512,
    chunk_workers: int = 1,
    chunk_lease: Callable[[], object] | None = None,
    check_cancelled: Callable[[], None] | None = None,
) -> Iterator[tuple[int, int, BatchAnnotatedSpectra]]:
    """Yield chunked annotated PSD estimates matching estimate_annotated_channel_psd."""
    values = np.asarray(data, dtype=np.float64)
    if values.ndim != 2 or not values.shape[1]:
        raise ValueError("Annotated spectrum requires samples by channels")
    if not frame_bounds:
        return

    n_samples, n_channels = values.shape
    segment_samples = int(round(float(ANALYSIS_CONTRACT["welch_segment_s"]) * sfreq))
    overlap = float(ANALYSIS_CONTRACT["welch_segment_overlap"])
    step = max(1, int(round(segment_samples * (1.0 - overlap))))
    artifact_peak_uv = float(ANALYSIS_CONTRACT["artifact_peak_uv"])
    flatline_ptp_uv = float(ANALYSIS_CONTRACT["flatline_peak_to_peak_uv"])
    resolved_chunk_workers = max(1, int(chunk_workers))
    resolved_workers = (
        1 if resolved_chunk_workers > 1
        else default_scientific_workers() if workers is None
        else max(1, int(workers))
    )
    chunk_size = max(1, int(chunk_windows))

    def evaluate(chunk_start: int, chunk_stop: int) -> tuple[int, int, BatchAnnotatedSpectra]:
        if check_cancelled is not None:
            check_cancelled()
        chunk_bounds = frame_bounds[chunk_start:chunk_stop]
        lease = chunk_lease() if chunk_lease is not None else nullcontext()
        with lease:
            return (
                chunk_start,
                chunk_stop,
                _evaluate_window_chunk(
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
                    workers=resolved_workers,
                ),
            )

    if resolved_chunk_workers == 1:
        for chunk_start in range(0, len(frame_bounds), chunk_size):
            yield evaluate(chunk_start, min(len(frame_bounds), chunk_start + chunk_size))
        return

    pending: deque = deque()
    with ThreadPoolExecutor(max_workers=resolved_chunk_workers, thread_name_prefix="spectral-chunk") as pool:
        for chunk_start in range(0, len(frame_bounds), chunk_size):
            chunk_stop = min(len(frame_bounds), chunk_start + chunk_size)
            pending.append(pool.submit(evaluate, chunk_start, chunk_stop))
            if len(pending) >= resolved_chunk_workers:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()


def _evaluate_window_chunk(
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
    workers: int,
) -> BatchAnnotatedSpectra:
    window_starts, unique_starts, start_to_idx, unique_segments = build_welch_window_segments(
        values, chunk_bounds, segment_samples, step, policy_name="Annotated spectrum",
    )
    (
        freqs, band_psd, seg_all_finite, seg_peak_uv, seg_amp_bad,
        seg_flatline, seg_clipping, seg_clean, seg_min, seg_max,
    ) = _evaluate_segments_batch(
        unique_segments, sfreq, low_hz, high_hz, artifact_peak_uv, flatline_ptp_uv, workers=workers,
    )

    w_count = len(chunk_bounds)
    f_count = freqs.size
    psd = np.full((w_count, n_channels, f_count), np.nan, dtype=np.float64)
    clean_counts = np.zeros((w_count, n_channels), dtype=int)
    accepted_counts = np.zeros((w_count, n_channels), dtype=int)
    total_segments = np.asarray([len(starts) for starts in window_starts], dtype=int)
    valid_channels = np.zeros((w_count, n_channels), dtype=bool)
    non_finite_counts = np.zeros((w_count, n_channels), dtype=int)
    win_peak_uv = np.full((w_count, n_channels), np.nan, dtype=np.float64)
    ev_peak_uv = np.full((w_count, n_channels), np.nan, dtype=np.float64)
    seg_gap_detected = np.zeros((w_count, n_channels), dtype=bool)
    full_gap_detected = np.zeros((w_count, n_channels), dtype=bool)
    channel_reasons: list[list[list[str]]] = [[[] for _ in range(n_channels)] for _ in range(w_count)]

    by_seg_count: dict[int, list[int]] = {}
    mapped_indices: list[list[int]] = []
    for w_idx, starts in enumerate(window_starts):
        indices = [start_to_idx[pos] for pos in starts]
        mapped_indices.append(indices)
        by_seg_count.setdefault(len(indices), []).append(w_idx)

    seg_any_amp_all = np.zeros((w_count, n_channels), dtype=bool)
    seg_any_flat_all = np.zeros((w_count, n_channels), dtype=bool)
    seg_any_clip_all = np.zeros((w_count, n_channels), dtype=bool)
    tiled_finite_mask = np.zeros(w_count, dtype=bool)
    full_peak_all = np.full((w_count, n_channels), np.nan, dtype=np.float64)
    full_amp_bad_all = np.zeros((w_count, n_channels), dtype=bool)
    full_flat_all = np.zeros((w_count, n_channels), dtype=bool)
    full_clip_all = np.zeros((w_count, n_channels), dtype=bool)

    for group_rows in by_seg_count.values():
        row_arr = np.asarray(group_rows, dtype=int)
        seg_idx = np.asarray([mapped_indices[w_idx] for w_idx in group_rows], dtype=int)
        g_finite = seg_all_finite[seg_idx]
        g_acc = np.sum(g_finite, axis=1)
        g_clean = np.sum(seg_clean[seg_idx], axis=1)
        g_sum = np.einsum("wkcf,wkc->wcf", band_psd[seg_idx], g_finite.astype(np.float64))
        g_valid = g_acc > 0
        g_psd = np.full((len(group_rows), n_channels, f_count), np.nan, dtype=np.float64)
        if np.any(g_valid):
            averaged = g_sum[g_valid] / g_acc[g_valid, None]
            density = np.maximum(averaged, 1e-20)
            density[np.all(averaged == 0.0, axis=1)] = 0.0
            g_psd[g_valid] = density
        psd[row_arr] = g_psd
        accepted_counts[row_arr] = g_acc
        clean_counts[row_arr] = g_clean
        valid_channels[row_arr] = g_valid

        seg_gap_detected[row_arr] = np.any(~g_finite, axis=1)
        seg_any_amp_all[row_arr] = np.any(seg_amp_bad[seg_idx], axis=1)
        seg_any_flat_all[row_arr] = np.any(seg_flatline[seg_idx], axis=1)
        seg_any_clip_all[row_arr] = np.any(seg_clipping[seg_idx], axis=1)
        masked_peaks = np.where(g_finite, seg_peak_uv[seg_idx], -np.inf)
        g_ev_peak = np.max(masked_peaks, axis=1)
        ev_peak_uv[row_arr] = np.where(np.isfinite(g_ev_peak), g_ev_peak, np.nan)

        g_tiled = np.asarray([
            window_starts[w][-1] + segment_samples == chunk_bounds[w][1]
            and bool(g_finite[pos].all())
            for pos, w in enumerate(group_rows)
        ], dtype=bool)
        if np.any(g_tiled):
            t_rows = row_arr[g_tiled]
            t_seg = seg_idx[g_tiled]
            t_peak = np.max(seg_peak_uv[t_seg], axis=1)
            t_min = np.min(seg_min[t_seg], axis=1)
            t_max = np.max(seg_max[t_seg], axis=1)
            tiled_finite_mask[t_rows] = True
            full_peak_all[t_rows] = t_peak
            win_peak_uv[t_rows] = t_peak
            full_amp_bad_all[t_rows] = t_peak > artifact_peak_uv
            full_flat_all[t_rows] = (t_max - t_min) * 1e6 < flatline_ptp_uv

            t_bounds = [chunk_bounds[int(w)] for w in t_rows]
            win_len = t_bounds[0][1] - t_bounds[0][0]
            uniform_len = all(e - s == win_len for s, e in t_bounds)
            if uniform_len and len(t_bounds) >= 2:
                step_w = t_bounds[1][0] - t_bounds[0][0]
                uniform_step = step_w > 0 and all(
                    t_bounds[i][0] - t_bounds[i - 1][0] == step_w for i in range(1, len(t_bounds))
                )
            else:
                step_w = 1
                uniform_step = uniform_len and len(t_bounds) == 1
            if uniform_step:
                span = values[t_bounds[0][0]:t_bounds[-1][1]]
                strided = np.swapaxes(np.lib.stride_tricks.sliding_window_view(span, win_len, axis=0)[::step_w], 1, 2)
                full_clip_all[t_rows] = _clipping_mask(
                    strided, np.ones((len(t_rows), n_channels), dtype=bool), t_min, t_max,
                )
            else:
                for pos, w_idx in enumerate(t_rows):
                    s_w, e_w = chunk_bounds[int(w_idx)]
                    full_clip_all[w_idx] = _clipping_mask(
                        values[s_w:e_w], np.ones(n_channels, dtype=bool), t_min[pos], t_max[pos],
                    )

    for w_idx, (start_sample, end_sample) in enumerate(chunk_bounds):
        if tiled_finite_mask[w_idx]:
            full_all_finite = np.ones(n_channels, dtype=bool)
            full_non_finite = np.zeros(n_channels, dtype=int)
            full_peak = full_peak_all[w_idx]
            full_amp_bad = full_amp_bad_all[w_idx]
            full_flatline = full_flat_all[w_idx]
            full_clipping = full_clip_all[w_idx]
            full_finite = None
        else:
            window_slice = values[start_sample:end_sample]
            full_finite = np.isfinite(window_slice)
            full_all_finite = full_finite.all(axis=0)
            full_non_finite = np.count_nonzero(~full_finite, axis=0)
            safe_full = np.where(full_finite, window_slice, 0.0)
            full_peak = np.max(np.abs(safe_full), axis=0) * 1e6
            full_min = np.min(np.where(full_finite, window_slice, np.inf), axis=0)
            full_max = np.max(np.where(full_finite, window_slice, -np.inf), axis=0)
            full_amp_bad = full_all_finite & (full_peak > artifact_peak_uv)
            full_flatline = full_all_finite & ((full_max - full_min) * 1e6 < flatline_ptp_uv)
            full_clipping = _clipping_mask(window_slice, full_all_finite, full_min, full_max)

        non_finite_counts[w_idx] = full_non_finite
        seg_gap = seg_gap_detected[w_idx]
        full_gap_detected[w_idx] = full_non_finite > 0
        seg_any_amp = seg_any_amp_all[w_idx]
        seg_any_flat = seg_any_flat_all[w_idx]
        seg_any_clip = seg_any_clip_all[w_idx]

        for c in range(n_channels):
            if (
                full_all_finite[c]
                and not full_amp_bad[c]
                and not full_flatline[c]
                and not full_clipping[c]
                and not seg_gap[c]
                and not seg_any_amp[c]
                and not seg_any_flat[c]
                and not seg_any_clip[c]
            ):
                if not tiled_finite_mask[w_idx]:
                    win_peak_uv[w_idx, c] = float(full_peak[c])
                continue
            win_reasons: list[str] = []
            if not full_all_finite[c]:
                win_reasons.append("non_finite")
            else:
                if full_amp_bad[c]:
                    win_reasons.append("amplitude_threshold")
                if full_flatline[c]:
                    win_reasons.append("flatline")
                if full_clipping[c]:
                    win_reasons.append("clipping")
            seg_reasons: list[str] = []
            if seg_gap[c]:
                seg_reasons.append("non_finite")
            if seg_any_amp[c]:
                seg_reasons.append("amplitude_threshold")
            if seg_any_flat[c]:
                seg_reasons.append("flatline")
            if seg_any_clip[c]:
                seg_reasons.append("clipping")
            channel_reasons[w_idx][c] = list(dict.fromkeys((*win_reasons, *seg_reasons)))

            if not tiled_finite_mask[w_idx]:
                if full_all_finite[c]:
                    win_peak_uv[w_idx, c] = float(full_peak[c])
                elif valid_channels[w_idx, c] and full_finite is not None:
                    finite_vals = window_slice[full_finite[:, c], c]
                    if finite_vals.size:
                        win_peak_uv[w_idx, c] = float(np.max(np.abs(finite_vals)) * 1e6)

    return BatchAnnotatedSpectra(
        freqs=freqs,
        psd=psd,
        clean_counts=clean_counts,
        accepted_counts=accepted_counts,
        total_segments=total_segments,
        valid_channels=valid_channels,
        non_finite_counts=non_finite_counts,
        win_peak_uv=win_peak_uv,
        ev_peak_uv=ev_peak_uv,
        seg_gap_detected=seg_gap_detected,
        full_gap_detected=full_gap_detected,
        channel_reasons=channel_reasons,
    )
