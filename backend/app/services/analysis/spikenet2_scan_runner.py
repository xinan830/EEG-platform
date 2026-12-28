"""Chunked, globally aligned SpikeNet2 scan execution with strict cancellation fencing."""

from __future__ import annotations

from collections import Counter
import math
from threading import Event
from typing import Any, Callable, Sequence

import numpy as np

from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_CANDIDATE_RULES_VERSION,
    SpikeNet2ChannelMapping,
    SpikeNet2GridWindow,
)
from app.scientific.primitives import (
    SpikeNet2ScoredWindow,
    extract_aligned_128hz_windows_from_clean_run,
    generate_spikenet2_candidates,
    preprocess_spikenet2_window,
    resample_filter_margin_raw_samples,
    volts_to_microvolts_once,
)

DEFAULT_GENERATION_THRESHOLD = 0.5
DEFAULT_MERGE_GAP_S = 0.5
DEFAULT_MAX_SUPPRESSED_CHANNELS = 36


def _contiguous_true_runs(mask: np.ndarray) -> list[tuple[int, int]]:
    runs: list[tuple[int, int]] = []
    n = len(mask)
    idx = 0
    while idx < n:
        if not mask[idx]:
            idx += 1
            continue
        end = idx + 1
        while end < n and mask[end]:
            end += 1
        runs.append((idx, end))
        idx = end
    return runs


def _group_windows_by_chunk(
    windows: Sequence[SpikeNet2GridWindow],
    chunk_duration_s: float,
) -> list[list[SpikeNet2GridWindow]]:
    if not windows:
        return []
    chunk_s = max(1.0, float(chunk_duration_s))
    chunks: list[list[SpikeNet2GridWindow]] = []
    current: list[SpikeNet2GridWindow] = [windows[0]]
    chunk_start_s = windows[0].start_s
    for win in windows[1:]:
        if win.start_s - chunk_start_s >= chunk_s:
            chunks.append(current)
            current = [win]
            chunk_start_s = win.start_s
        else:
            current.append(win)
    chunks.append(current)
    return chunks


def _mark_interval_false(mask: np.ndarray, origin: int, start_sample: int, end_sample: int) -> None:
    lo = max(0, start_sample - origin)
    hi = min(len(mask), end_sample - origin)
    if hi > lo:
        mask[lo:hi] = False


def execute_spikenet2_scan(
    *,
    access_session: Any,
    mapping: SpikeNet2ChannelMapping,
    windows: Sequence[SpikeNet2GridWindow],
    sfreq_hz: float,
    total_samples: int,
    quality_rejection_intervals: Sequence[tuple[float, float]],
    engine: Any,
    chunk_duration_s: float,
    batch_size: int,
    cancel_event: Event,
    is_epoch_valid: Callable[[], bool],
    on_progress: Callable[[float], None],
) -> tuple[list[SpikeNet2ScoredWindow], dict[str, int], float] | None:
    """Scan all planned windows in aligned chunks; returns ``None`` if cancelled/invalidated."""
    if not windows:
        return [], {}, 0.0

    margin = resample_filter_margin_raw_samples(sfreq_hz)
    chunks = _group_windows_by_chunk(windows, chunk_duration_s)
    scored_windows: list[SpikeNet2ScoredWindow] = []
    excluded_reasons: Counter[str] = Counter()
    rejected_sample_intervals = [
        (int(math.floor(s * sfreq_hz)), int(math.ceil(e * sfreq_hz)))
        for s, e in quality_rejection_intervals
        if e > s
    ]
    source_idx = list(mapping.source_indices)

    for chunk_idx, chunk_wins in enumerate(chunks):
        if cancel_event.is_set() or not is_epoch_valid():
            return None

        raw_lo = min(w.raw_start_sample for w in chunk_wins)
        raw_hi = max(w.raw_end_sample for w in chunk_wins)
        read_lo = max(0, raw_lo - margin)
        read_hi = min(total_samples, raw_hi + margin)

        if hasattr(access_session, "read_samples"):
            block = access_session.read_samples(read_lo, read_hi, list(mapping.source_names))
            raw_vals = np.asarray(block.values, dtype=np.float64)
            sub_volts = raw_vals.T if raw_vals.shape == (read_hi - read_lo, len(mapping.source_names)) else raw_vals
        else:
            block = access_session.read(read_lo, read_hi)
            data = np.asarray(block.data, dtype=np.float64)
            if data.shape == (read_hi - read_lo, len(access_session.channel_names)):
                data = data.T
            sub_volts = np.asarray(data[source_idx, :], dtype=np.float64)
        if cancel_event.is_set() or not is_epoch_valid():
            return None

        actual_len = int(sub_volts.shape[1])

        gap_mask = np.ones(actual_len, dtype=bool)
        for iv in getattr(block, "unavailable_intervals", ()) or ():
            iv_start = int(getattr(iv, "start_sample", 0))
            iv_end = int(getattr(iv, "end_sample", 0))
            _mark_interval_false(gap_mask, read_lo, iv_start, iv_end)
        quality_mask = np.ones(actual_len, dtype=bool)
        for r_lo, r_hi in rejected_sample_intervals:
            _mark_interval_false(quality_mask, read_lo, r_lo, r_hi)
        finite_mask = np.all(np.isfinite(sub_volts), axis=0)
        valid_mask = gap_mask & quality_mask & finite_mask

        extracted: dict[int, np.ndarray] = {}
        for r_start, r_end in _contiguous_true_runs(valid_mask):
            seg_volts = sub_volts[:, r_start:r_end]
            seg_uv = volts_to_microvolts_once(seg_volts)
            seg_windows = extract_aligned_128hz_windows_from_clean_run(
                seg_uv,
                run_raw_start=read_lo + r_start,
                sfreq_hz=sfreq_hz,
                target_windows=chunk_wins,
                touches_recording_start=(read_lo + r_start == 0),
                touches_recording_end=(read_lo + r_end >= total_samples),
            )
            extracted.update(seg_windows)

        pending_tensors: list[np.ndarray] = []
        pending_meta: list[tuple[SpikeNet2GridWindow, int]] = []
        chunk_scored: dict[int, SpikeNet2ScoredWindow] = {}

        for win in chunk_wins:
            seg_19 = extracted.get(win.window_index)
            if seg_19 is None:
                lo = max(0, win.raw_start_sample - read_lo)
                hi = min(actual_len, win.raw_end_sample - read_lo)
                if hi <= lo or not np.all(gap_mask[lo:hi]):
                    reason = "gap_or_unavailable"
                elif not np.all(quality_mask[lo:hi]):
                    reason = "quality_rejected"
                elif not np.all(finite_mask[lo:hi]):
                    reason = "non_finite_input"
                else:
                    reason = "filter_edge_invalid"
                excluded_reasons[reason] += 1
                chunk_scored[win.window_index] = SpikeNet2ScoredWindow(
                    window_index=win.window_index,
                    start_s=win.start_s,
                    end_s=win.end_s,
                    raw_start_sample=win.raw_start_sample,
                    raw_end_sample=win.raw_end_sample,
                    score=None,
                    is_valid=False,
                    invalid_reason=reason,
                    suppressed_channel_count=0,
                )
                continue

            prep = preprocess_spikenet2_window(seg_19)
            if not prep.is_valid or prep.tensor_f32 is None:
                reason = prep.invalid_reason or "preprocess_invalid"
                excluded_reasons[reason] += 1
                chunk_scored[win.window_index] = SpikeNet2ScoredWindow(
                    window_index=win.window_index,
                    start_s=win.start_s,
                    end_s=win.end_s,
                    raw_start_sample=win.raw_start_sample,
                    raw_end_sample=win.raw_end_sample,
                    score=None,
                    is_valid=False,
                    invalid_reason=reason,
                    suppressed_channel_count=len(prep.suppressed_channel_indices),
                )
                continue

            pending_tensors.append(prep.tensor_f32)
            pending_meta.append((win, len(prep.suppressed_channel_indices)))

        # Bounded CPU inference batches.
        step = max(1, int(batch_size))
        for offset in range(0, len(pending_tensors), step):
            if cancel_event.is_set() or not is_epoch_valid():
                return None
            batch_arr = np.stack(pending_tensors[offset:offset + step], axis=0).astype(np.float32, copy=False)
            scores = engine.predict_batch(batch_arr)
            for (win, supp_cnt), sc in zip(pending_meta[offset:offset + step], scores):
                chunk_scored[win.window_index] = SpikeNet2ScoredWindow(
                    window_index=win.window_index,
                    start_s=win.start_s,
                    end_s=win.end_s,
                    raw_start_sample=win.raw_start_sample,
                    raw_end_sample=win.raw_end_sample,
                    score=float(sc),
                    is_valid=True,
                    invalid_reason=None,
                    suppressed_channel_count=supp_cnt,
                )

        scored_windows.extend(chunk_scored[w.window_index] for w in chunk_wins)
        on_progress((chunk_idx + 1) / len(chunks))

    _, valid_coverage_s, _, _ = generate_spikenet2_candidates(
        scored_windows,
        generation_threshold=DEFAULT_GENERATION_THRESHOLD,
        merge_gap_s=DEFAULT_MERGE_GAP_S,
        max_suppressed_channels=DEFAULT_MAX_SUPPRESSED_CHANNELS,
    )
    return scored_windows, dict(excluded_reasons), valid_coverage_s


def build_candidate_events_payload(
    scored_windows: Sequence[SpikeNet2ScoredWindow],
    *,
    generation_threshold: float,
    merge_gap_s: float,
    max_suppressed_channels: int,
) -> tuple[list[dict[str, Any]], float, float | None, str]:
    """Convert raw window scores into repository-ready event dicts + coverage."""
    cands, valid_s, valid_min, _ = generate_spikenet2_candidates(
        scored_windows,
        generation_threshold=generation_threshold,
        merge_gap_s=merge_gap_s,
        max_suppressed_channels=max_suppressed_channels,
    )
    events = [
        {
            "span_start_s": c.span_start_s,
            "span_end_s": c.span_end_s,
            "representative_time_s": c.representative_time_s,
            "representative_window_index": c.representative_window_index,
            "peak_score": c.peak_score,
            "window_count": c.window_count,
        }
        for c in cands
    ]
    return events, valid_s, valid_min, SPIKENET2_CANDIDATE_RULES_VERSION
