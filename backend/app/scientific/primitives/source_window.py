"""Clean-run limits and sample masks for source localization."""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

from app.scientific.contracts.source_bands import BandQualityPolicy, ResolvedFrequencyBand


def compute_band_quality_policy(band: ResolvedFrequencyBand, notch_hz: float | None) -> BandQualityPolicy:
    """Compute edge-transient trim, minimum clean-run length, and scientific warnings."""
    if not band.is_narrowband:
        return BandQualityPolicy(
            edge_trim_s=0.0,
            min_clean_run_s=0.0,
            min_effective_clean_duration_s=2.0,
            warnings=(),
        )

    edge_trim_s = round(min(1.0, max(0.25, 1.0 / band.low_hz)), 4)
    min_clean_run_s = round(max(2.0, 2.0 / band.low_hz) + 2.0 * edge_trim_s, 4)
    if band.low_hz < 4.0:
        min_effective_clean_duration_s = 8.0
    elif band.low_hz < 8.0:
        min_effective_clean_duration_s = 4.0
    else:
        min_effective_clean_duration_s = 3.0

    warnings: list[str] = []
    if band.low_hz < 4.0:
        warnings.append("Delta 低频段易受慢漂移和眼动残余影响，边缘已做瞬态保护，建议窗口 ≥ 20 秒。")
    if band.high_hz >= 30.0:
        warnings.append("高频段 (≥30 Hz) 易受肌电伪迹污染，建议开启伪迹剔除并谨慎解读。")
    if notch_hz is not None and (band.low_hz - 2.0) <= notch_hz <= (band.high_hz + 2.0):
        warnings.append(f"目标频段接近 {notch_hz:g} Hz 工频陷波，邻近频率可能存在幅值衰减。")
    return BandQualityPolicy(
        edge_trim_s=edge_trim_s,
        min_clean_run_s=min_clean_run_s,
        min_effective_clean_duration_s=min_effective_clean_duration_s,
        warnings=tuple(warnings),
    )


def build_window_artifact_mask(
    artifact_intervals: Any,
    kept_names: Sequence[str],
    start_sample: int,
    window_len: int,
) -> np.ndarray:
    """Build boolean mask of artifact samples inside [start_sample, start_sample + window_len)."""
    mask = np.zeros(window_len, dtype=bool)
    kept_fold = {c.casefold() for c in kept_names}
    for seg in artifact_intervals or ():
        seg_chs = {str(c).casefold() for c in (getattr(seg, "channels", ()) or ())}
        if seg_chs and not (seg_chs & kept_fold):
            continue
        rel_s = max(0, int(seg.start_sample) - start_sample)
        rel_e = min(window_len, int(seg.end_sample) - start_sample)
        if rel_e > rel_s:
            mask[rel_s:rel_e] = True
    return mask


def build_padded_valid_mask(
    prepared_data: np.ndarray,
    kept_indices: Sequence[int],
    artifact_intervals: Any,
    kept_names: Sequence[str],
    reject_artifacts: bool,
    start_sample: int,
    end_sample: int,
    total_samples: int,
    *,
    orig_sfreq: float,
    edge_trim_s: float,
    min_clean_run_s: float,
) -> tuple[np.ndarray, int, int]:
    """Build valid-sample mask padded around [start_sample, end_sample) for true continuous clean-run bounds."""
    trim_n = int(math.ceil(edge_trim_s * orig_sfreq)) if edge_trim_s > 0.0 else 0
    min_band_n = int(math.ceil(min_clean_run_s * orig_sfreq)) if min_clean_run_s > 0.0 else 0
    pad_margin = max(trim_n, min_band_n) + 1
    pad_start = max(0, start_sample - pad_margin)
    pad_end = min(total_samples, end_sample + pad_margin)

    padded_finite = np.all(np.isfinite(prepared_data[pad_start:pad_end, kept_indices]), axis=1)
    if reject_artifacts:
        padded_art = build_window_artifact_mask(
            artifact_intervals, kept_names, pad_start, pad_end - pad_start
        )
        padded_valid = padded_finite & (~padded_art)
    else:
        padded_valid = padded_finite
    return padded_valid, pad_start, pad_end
