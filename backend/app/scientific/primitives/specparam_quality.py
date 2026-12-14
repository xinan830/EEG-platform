"""Configurable 4-tier quality assessment (signal, aperiodic, periodic, model) for specparam."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Sequence

import numpy as np


@dataclass(frozen=True)
class SpecparamQualityThresholds:
    min_analysis_duration_s: float = 4.0
    exploratory_max_duration_s: float = 12.0
    short_window_max_duration_s: float = 30.0
    knee_recommended_duration_s: float = 120.0
    min_valid_subwindows: int = 3
    max_validation_blocks: int = 8
    max_exponent_ci_width: float = 0.80
    min_peak_to_residual_ratio: float = 3.5
    min_peak_presence_ratio: float = 0.70
    max_center_freq_std_hz: float = 1.0
    min_model_rsquared: float = 0.70
    max_model_mae: float = 0.15
    background_peak_limit: float = 0.05
    max_background_mae: float = 0.15
    max_bad_sample_ratio: float = 0.25

    def to_dict(self) -> dict[str, float | int]:
        return asdict(self)


DEFAULT_QUALITY_THRESHOLDS = SpecparamQualityThresholds()


def assess_signal_quality(
    *,
    effective_duration_s: float,
    bad_sample_ratio: float,
    thresholds: SpecparamQualityThresholds = DEFAULT_QUALITY_THRESHOLDS,
) -> tuple[str, tuple[str, ...]]:
    """Evaluate signal quality strictly from non-overlapping clean sample duration."""
    flags: list[str] = []
    if bad_sample_ratio > thresholds.max_bad_sample_ratio:
        flags.append("high_bad_sample_ratio")
    if effective_duration_s < thresholds.exploratory_max_duration_s:
        flags.append("exploratory_window")
        return "insufficient_data", tuple(flags)
    if effective_duration_s < thresholds.short_window_max_duration_s:
        flags.append("short_window")
        return "low_confidence", tuple(flags)
    if flags:
        return "low_confidence", tuple(flags)
    return "valid", ()


def assess_four_tier_channel_quality(
    *,
    signal_quality: str,
    signal_flags: Sequence[str],
    effective_duration_s: float,
    r_squared: float,
    mae: float,
    background_residual: np.ndarray,
    aperiodic_mode: str,
    knee: float | None,
    exponent: float,
    exponent_ci_low: float | None,
    exponent_ci_high: float | None,
    fit_freqs: np.ndarray,
    freq_min_hz: float,
    freq_max_hz: float,
    valid_subwindow_count: int,
    peak_statuses: Sequence[str],
    max_n_peaks: int,
    thresholds: SpecparamQualityThresholds = DEFAULT_QUALITY_THRESHOLDS,
) -> dict[str, object]:
    """Compute completely independent signal / aperiodic / periodic / model quality tiers."""
    # 1. Aperiodic quality (independent of hit_max_peaks and single-peak widths)
    ap_flags: list[str] = []
    knee_freq_hz: float | None = None
    if aperiodic_mode == "knee":
        if effective_duration_s < thresholds.knee_recommended_duration_s:
            ap_flags.append("knee_short_duration")
        if knee is not None and knee > 0.0 and exponent > 0.1:
            log_kf = math.log(knee) / exponent
            actual_lo = float(fit_freqs[0]) if fit_freqs.size > 0 else float(freq_min_hz)
            actual_hi = float(fit_freqs[-1]) if fit_freqs.size > 0 else float(freq_max_hz)
            if math.log(actual_lo) <= log_kf <= math.log(actual_hi):
                knee_freq_hz = math.exp(log_kf)
            else:
                ap_flags.append("knee_out_of_range")
        else:
            ap_flags.append("knee_out_of_range")

    if "knee_out_of_range" in ap_flags:
        exponent_ci_low = exponent_ci_high = None
    if exponent_ci_low is None or exponent_ci_high is None:
        ap_flags.append("exponent_ci_unavailable")
    elif exponent_ci_high - exponent_ci_low > thresholds.max_exponent_ci_width:
        ap_flags.append("wide_exponent_ci")
    if not background_residual.size or np.mean(np.abs(background_residual)) > thresholds.max_background_mae:
        ap_flags.append("high_aperiodic_residual")

    if effective_duration_s < thresholds.exploratory_max_duration_s or valid_subwindow_count < thresholds.min_valid_subwindows:
        aperiodic_quality = "insufficient_data"
    else:
        aperiodic_quality = "low_confidence" if ap_flags else "valid"

    # 2. Model quality (independent R^2, MAE, max peaks complexity)
    model_flags: list[str] = []
    if r_squared < thresholds.min_model_rsquared:
        model_flags.append("low_r_squared")
    if mae > thresholds.max_model_mae:
        model_flags.append("high_mae")
    if len(peak_statuses) >= int(max_n_peaks):
        model_flags.append("hit_max_peaks")
    model_quality = "low_confidence" if model_flags else "valid"

    # 3. Periodic quality (summarized strictly from validated candidate peaks)
    reliable_count = sum(1 for s in peak_statuses if s == "reliable")
    transient_count = sum(1 for s in peak_statuses if s == "transient")
    insufficient_count = sum(1 for s in peak_statuses if s == "insufficient_data")
    if (effective_duration_s < thresholds.exploratory_max_duration_s
            or valid_subwindow_count < thresholds.min_valid_subwindows
            or (peak_statuses and insufficient_count == len(peak_statuses))):
        periodic_quality = "insufficient_data"
    elif reliable_count > 0:
        periodic_quality = "valid"
    elif transient_count > 0:
        periodic_quality = "transient"
    elif peak_statuses:
        periodic_quality = "low_confidence"
    else:
        periodic_quality = "valid"

    # Overall channel quality status
    combined_flags = tuple([*signal_flags, *ap_flags, *model_flags])
    if signal_quality == "insufficient_data" or aperiodic_quality == "insufficient_data":
        overall_status = "insufficient_data"
    elif signal_quality != "valid" or aperiodic_quality != "valid" or model_quality != "valid":
        overall_status = "low_confidence"
    else:
        overall_status = "valid"

    return {
        "aperiodic_quality": aperiodic_quality,
        "periodic_quality": periodic_quality,
        "model_quality": model_quality,
        "quality_status": overall_status,
        "quality_flags": combined_flags,
        "knee_freq_hz": knee_freq_hz,
        "reliable_peak_count": reliable_count,
        "transient_peak_count": transient_count,
    }
