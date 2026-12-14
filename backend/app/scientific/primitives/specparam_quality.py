"""Three-tier quality assessment (signal, aperiodic, peak) for specparam decomposition."""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np


def _subwindow_prominence(
    freqs: np.ndarray,
    log10_psd: np.ndarray,
    cf: float,
    bw: float,
) -> float:
    half_peak = max(0.5 * bw, 0.5)
    inner = np.abs(freqs - cf) <= half_peak
    flank_left = (freqs >= cf - 2.0 * bw) & (freqs <= cf - 0.8 * bw)
    flank_right = (freqs >= cf + 0.8 * bw) & (freqs <= cf + 2.0 * bw)
    flank = flank_left | flank_right
    if not np.any(inner) or not np.any(flank):
        # Fallback to wider local neighborhood if near boundary
        flank = (np.abs(freqs - cf) > half_peak) & (np.abs(freqs - cf) <= max(3.0 * bw, 3.0))
    if not np.any(inner) or not np.any(flank):
        return 0.0
    peak_val = float(np.max(log10_psd[inner]))
    base_val = float(np.median(log10_psd[flank]))
    return max(0.0, peak_val - base_val)


def assess_peak_reliability(
    *,
    fit_freqs: np.ndarray,
    original_log10: np.ndarray,
    modeled_log10: np.ndarray,
    center_freq_hz: float,
    power_log10: float,
    bandwidth_hz: float,
    peak_width_min_hz: float,
    peak_width_max_hz: float,
    half_a_log10: np.ndarray | None,
    half_b_log10: np.ndarray | None,
) -> tuple[float, float | None, str, tuple[str, ...]]:
    """Evaluate peak-level SNR, split-half stability, and width boundary flags."""
    resid = np.asarray(original_log10, dtype=np.float64) - np.asarray(modeled_log10, dtype=np.float64)
    mad = float(np.median(np.abs(resid))) if resid.size > 0 else 0.0
    noise_floor = max(1.4826 * mad, 0.03)
    snr = float(power_log10 / noise_floor) if math.isfinite(power_log10) else 0.0

    stability: float | None = None
    if half_a_log10 is not None and half_b_log10 is not None and half_a_log10.size == fit_freqs.size:
        prom_a = _subwindow_prominence(fit_freqs, half_a_log10, center_freq_hz, bandwidth_hz)
        prom_b = _subwindow_prominence(fit_freqs, half_b_log10, center_freq_hz, bandwidth_hz)
        stability = float(np.clip(min(prom_a, prom_b) / max(power_log10, 1e-6), 0.0, 1.0))

    flags: list[str] = []
    if abs(bandwidth_hz - float(peak_width_min_hz)) < 0.05:
        flags.append("width_lower_bound")
    if abs(bandwidth_hz - float(peak_width_max_hz)) < 0.05:
        flags.append("width_upper_bound")
    if snr < 3.5 or power_log10 < 0.25:
        flags.append("low_snr")
    if stability is not None and stability < 0.35:
        flags.append("unstable_across_subwindows")

    is_reliable = (
        snr >= 3.5
        and power_log10 >= 0.25
        and (stability is None or stability >= 0.35)
    )
    status = "reliable" if is_reliable else "low_confidence"
    return snr, stability, status, tuple(flags)


def assess_channel_quality(
    *,
    clean_segments: int,
    r_squared: float,
    aperiodic_mode: str,
    knee: float | None,
    exponent: float,
    fit_freqs: np.ndarray,
    freq_min_hz: float,
    freq_max_hz: float,
    peak_count: int,
    max_n_peaks: int,
) -> tuple[str, str, str, float | None, tuple[str, ...]]:
    """Decouple signal_quality and aperiodic_quality from single-peak width flags."""
    signal_flags: list[str] = []
    if clean_segments < 5:
        signal_flags.append("short_window")
    signal_quality = "low_confidence" if signal_flags else "valid"

    aperiodic_flags: list[str] = []
    knee_freq_hz: float | None = None
    if aperiodic_mode == "knee":
        if knee is not None and knee > 0.0 and exponent > 0.1:
            kf = float(knee ** (1.0 / exponent))
            actual_lo = float(fit_freqs[0]) if fit_freqs.size > 0 else float(freq_min_hz)
            actual_hi = float(fit_freqs[-1]) if fit_freqs.size > 0 else float(freq_max_hz)
            if math.isfinite(kf) and actual_lo <= kf <= actual_hi:
                knee_freq_hz = kf
            else:
                aperiodic_flags.append("knee_out_of_range")
        else:
            aperiodic_flags.append("knee_out_of_range")

    if r_squared < 0.70:
        aperiodic_flags.append("low_r_squared")
    if peak_count >= int(max_n_peaks):
        aperiodic_flags.append("hit_max_peaks")
    aperiodic_quality = "low_confidence" if aperiodic_flags else "valid"

    combined_flags = tuple([*signal_flags, *aperiodic_flags])
    channel_status = "low_confidence" if combined_flags else "valid"
    return signal_quality, aperiodic_quality, channel_status, knee_freq_hz, combined_flags
