"""Shared segment-level EEG quality checks for Welch and STFT primitives."""

from __future__ import annotations

import numpy as np

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT


def _clipping_mask(values: np.ndarray, finite_all: np.ndarray, min_vals: np.ndarray, max_vals: np.ndarray) -> np.ndarray:
    """Vectorized clipping detector across axis=-2 for 2D (N, C) or 3D (S, N, C)."""
    sample_count = values.shape[-2]
    required = max(
        int(ANALYSIS_CONTRACT["clipping_minimum_samples"]),
        int(np.ceil(sample_count * float(ANALYSIS_CONTRACT["clipping_minimum_ratio"]))),
    )
    if required > sample_count:
        return np.zeros_like(finite_all, dtype=bool)
    at_minimum = np.count_nonzero(values == np.expand_dims(min_vals, axis=-2), axis=-2) >= required
    at_maximum = (max_vals != min_vals) & (
        np.count_nonzero(values == np.expand_dims(max_vals, axis=-2), axis=-2) >= required
    )
    return finite_all & (at_minimum | at_maximum)


def _evaluate_segment_quality_batch(
    segments: np.ndarray,
    artifact_peak_uv: float,
    flatline_ptp_uv: float,
) -> tuple[np.ndarray, ...]:
    seg_finite = np.isfinite(segments)
    seg_all_finite = seg_finite.all(axis=1)
    if seg_finite.all():
        safe_segments = segments
        seg_peak_uv = np.max(np.abs(segments), axis=1) * 1e6
        seg_min = np.min(segments, axis=1)
        seg_max = np.max(segments, axis=1)
    else:
        safe_segments = np.where(seg_finite, segments, 0.0)
        seg_peak_uv = np.max(np.abs(safe_segments), axis=1) * 1e6
        seg_min = np.min(np.where(seg_finite, segments, np.inf), axis=1)
        seg_max = np.max(np.where(seg_finite, segments, -np.inf), axis=1)
    seg_amp_bad = seg_all_finite & (seg_peak_uv > artifact_peak_uv)
    seg_flatline = seg_all_finite & ((seg_max - seg_min) * 1e6 < flatline_ptp_uv)
    seg_clipping = _clipping_mask(segments, seg_all_finite, seg_min, seg_max)
    seg_clean = seg_all_finite & ~seg_amp_bad & ~seg_flatline & ~seg_clipping
    return (
        safe_segments, seg_all_finite, seg_peak_uv, seg_amp_bad,
        seg_flatline, seg_clipping, seg_clean, seg_min, seg_max,
    )
