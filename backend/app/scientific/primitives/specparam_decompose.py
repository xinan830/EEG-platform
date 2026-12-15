"""FOOOF / specparam v3.1 periodic + aperiodic EEG spectrum decomposition engine."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable, Literal, Sequence

import numpy as np
from specparam import SpectralModel

from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled
from app.scientific.primitives.specparam_peak_validation import (
    assign_block_peaks,
    build_bad_sample_mask,
    compute_clean_welch_psd_uv2,
    compute_non_overlapping_block_spectra,
    extract_block_peak_and_exponent_evidence,
    validate_candidate_peak,
)
from app.scientific.primitives.specparam_quality import (
    DEFAULT_QUALITY_THRESHOLDS,
    SpecparamQualityThresholds,
    assess_four_tier_channel_quality,
    assess_signal_quality,
)

SPECPARAM_PANEL_ALGORITHM_VERSION = "specparam-decompose-v3.1"

_BAND_RULES: tuple[tuple[str, float, float, str], ...] = (
    ("Delta", 0.0, 4.0, "#6366F1"),
    ("Theta", 4.0, 8.0, "#10B981"),
    ("Alpha", 8.0, 13.0, "#F59E0B"),
    ("Beta", 13.0, 30.0, "#EF4444"),
    ("Gamma", 30.0, 200.0, "#EC4899"),
)


class SpecparamUnavailableError(ValueError):
    """Raised when input frequency range or clean signal cannot support specparam fitting."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SpecparamPeakResult:
    band: str
    color_hex: str
    center_freq_hz: float
    power_log10: float
    bandwidth_hz: float
    sigma_hz: float
    curve_log10: tuple[float, ...]
    peak_to_residual_ratio: float | None = None
    peak_presence_ratio: float | None = None
    center_frequency_std_hz: float | None = None
    valid_subwindow_count: int = 0
    temporal_stability: float | None = None
    quality_status: str = "unknown"
    quality_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpecparamChannelResult:
    channel: str
    success: bool
    reason: str | None
    offset: float | None
    exponent: float | None
    knee: float | None
    r_squared: float | None
    mae: float | None
    original_log10: tuple[float, ...]
    modeled_log10: tuple[float, ...]
    aperiodic_log10: tuple[float, ...]
    flattened_log10: tuple[float, ...]
    peaks: tuple[SpecparamPeakResult, ...]
    knee_freq_hz: float | None = None
    exponent_ci_low: float | None = None
    exponent_ci_high: float | None = None
    quality_status: str = "unknown"
    quality_flags: tuple[str, ...] = ()
    signal_quality: str = "unknown"
    aperiodic_quality: str = "unknown"
    periodic_quality: str = "unknown"
    model_quality: str = "unknown"
    reliable_peak_count: int = 0
    transient_peak_count: int = 0
    valid_subwindow_count: int = 0
    diagnostic: str | None = None


@dataclass(frozen=True)
class SpecparamDecompositionResult:
    freqs_hz: tuple[float, ...]
    requested_freq_min_hz: float
    requested_freq_max_hz: float
    effective_freq_min_hz: float
    effective_freq_max_hz: float
    frequency_resolution_hz: float
    effective_duration_s: float
    aperiodic_mode: str
    clean_segment_count: int
    total_segment_count: int
    welch_window_s: float
    channels: tuple[SpecparamChannelResult, ...]
    warnings: tuple[str, ...]
    thresholds: SpecparamQualityThresholds = DEFAULT_QUALITY_THRESHOLDS


def _classify_band(center_freq_hz: float) -> tuple[str, str]:
    for name, lo, hi, color in _BAND_RULES:
        if lo <= center_freq_hz < hi:
            return name, color
    return "Gamma", "#EC4899"


def _compute_clean_welch_psd_uv2(
    values_v: np.ndarray,
    sfreq: float,
    bad_mask: np.ndarray,
    thresholds: SpecparamQualityThresholds,
    check_cancelled: Callable[[], None] = lambda: None,
) -> tuple[np.ndarray, np.ndarray, int, int, int, float, float]:
    try:
        return compute_clean_welch_psd_uv2(
            values_v, sfreq, bad_mask, thresholds.min_analysis_duration_s, check_cancelled,
        )
    except ValueError as exc:
        code, _, msg = str(exc).partition(":")
        raise SpecparamUnavailableError(code, msg or str(exc)) from exc


def _failed_channel(ch_name: str, reason: str, diagnostic: str | None = None) -> SpecparamChannelResult:
    return SpecparamChannelResult(
        channel=ch_name, success=False, reason=reason,
        offset=None, exponent=None, knee=None, r_squared=None, mae=None,
        original_log10=(), modeled_log10=(), aperiodic_log10=(), flattened_log10=(), peaks=(),
        quality_status="invalid", quality_flags=(reason,),
        signal_quality="invalid", aperiodic_quality="invalid",
        periodic_quality="invalid", model_quality="invalid",
        diagnostic=diagnostic,
    )


def compute_specparam_decomposition(
    values_v: np.ndarray,
    sfreq: float,
    channels: Sequence[str],
    *,
    freq_min_hz: float = 2.0,
    freq_max_hz: float = 40.0,
    aperiodic_mode: Literal["fixed", "knee"] = "fixed",
    max_n_peaks: int = 5,
    min_peak_height: float = 0.20,
    peak_width_min_hz: float = 1.0,
    peak_width_max_hz: float = 8.0,
    peak_threshold: float = 2.5,
    notch_hz: float | None = 50.0,
    filter_low_hz: float | None = None,
    filter_high_hz: float | None = None,
    bad_intervals_samples: Sequence[tuple[int, int]] = (),
    thresholds: SpecparamQualityThresholds = DEFAULT_QUALITY_THRESHOLDS,
    check_cancelled: Callable[[], None] = lambda: None,
) -> SpecparamDecompositionResult:
    """Compute clean 4s Welch PSD, non-overlapping block peak validation, and 4-tier quality."""
    data = np.asarray(values_v, dtype=np.float64)
    check_cancelled()
    if data.ndim != 2 or data.shape[1] != len(channels) or data.shape[1] == 0:
        raise ValueError("输入信号维度与通道列表不匹配")

    rate = float(sfreq)
    if not math.isfinite(rate) or rate <= 0:
        raise ValueError("采样率必须为有限正数")
    warnings: list[str] = []
    if filter_low_hz is not None:
        min_allowed = max(float(filter_low_hz) * 1.5, float(filter_low_hz) + 0.5)
        if float(freq_min_hz) < min_allowed - 1e-9:
            raise SpecparamUnavailableError(
                "FILTER_FIT_BAND_INCOMPATIBLE",
                f"拟合低频下限 {float(freq_min_hz):.1f} Hz 过接近或低于高通截止 {float(filter_low_hz):.1f} Hz（至少应 ≥ {min_allowed:.1f} Hz）。",
            )
    if filter_high_hz is not None:
        max_allowed = float(filter_high_hz) * 0.9
        if float(freq_max_hz) > max_allowed + 1e-9:
            raise SpecparamUnavailableError(
                "FILTER_FIT_BAND_INCOMPATIBLE",
                f"拟合高频上限 {float(freq_max_hz):.1f} Hz 超出低通滤波安全上限 {max_allowed:.1f} Hz（lowpass={float(filter_high_hz):.1f} Hz）。",
            )

    effective_max = min(float(freq_max_hz), rate / 2.0 - 1.0)
    if notch_hz is not None and math.isfinite(float(notch_hz)) and float(notch_hz) > 0:
        notch_guard = float(notch_hz) - 5.0
        if effective_max > notch_guard:
            effective_max = notch_guard
            warnings.append(f"拟合高频上限已自动限制至 {effective_max:.1f} Hz，以避开 {float(notch_hz):.0f} Hz 陷波凹坑。")
    if effective_max <= float(freq_min_hz) + 4.0:
        raise SpecparamUnavailableError(
            "INVALID_FREQ_RANGE",
            f"有效拟合频段 [{freq_min_hz:.1f}, {effective_max:.1f}] Hz 过窄，无法拟合 1/f 模型。",
        )

    bad_mask = build_bad_sample_mask(data.shape[0], data, bad_intervals_samples)
    bad_sample_ratio = float(np.mean(bad_mask))
    freqs, psd_uv2, nperseg, clean_segments, total_segments, welch_window_s, effective_duration_s = (
        _compute_clean_welch_psd_uv2(data, rate, bad_mask, thresholds, check_cancelled)
    )
    freq_resolution_hz = rate / float(nperseg)
    signal_quality, signal_flags = assess_signal_quality(
        effective_duration_s=effective_duration_s,
        bad_sample_ratio=bad_sample_ratio,
        thresholds=thresholds,
    )
    if effective_duration_s < thresholds.exploratory_max_duration_s:
        warnings.append(
            f"当前有效时长 {effective_duration_s:.1f} 秒（< {thresholds.exploratory_max_duration_s:.0f} 秒），仅提供探索性频谱，可信峰判定与地形图已禁用。"
        )

    block_freqs, block_log10_list = compute_non_overlapping_block_spectra(
        data, rate, bad_mask, nperseg, freqs, float(freq_min_hz), float(effective_max), thresholds,
        check_cancelled,
    )

    model_options = dict(
        aperiodic_mode=aperiodic_mode,
        periodic_mode="gaussian",
        peak_width_limits=[float(peak_width_min_hz), float(peak_width_max_hz)],
        max_n_peaks=int(max_n_peaks),
        min_peak_height=float(min_peak_height),
        peak_threshold=float(peak_threshold),
        verbose=False,
    )
    fit_freqs_out: tuple[float, ...] = ()
    channel_results: list[SpecparamChannelResult] = []
    for idx, ch_name in enumerate(channels):
        check_cancelled()
        spectrum = np.maximum(psd_uv2[idx], 1e-12)
        if not np.any(spectrum > 1e-11):
            channel_results.append(_failed_channel(ch_name, "flat_or_zero_spectrum"))
            continue

        model = SpectralModel(**model_options)
        try:
            check_cancelled()
            model.fit(freqs, spectrum, [float(freq_min_hz), float(effective_max)])
            check_cancelled()
            fit_freqs = np.asarray(model.data.freqs, dtype=np.float64)
            if not fit_freqs_out and fit_freqs.size > 0:
                fit_freqs_out = tuple(round(float(f), 4) for f in fit_freqs)

            ap = np.asarray(model.results.get_params("aperiodic", version="fit"), dtype=np.float64)
            if ap.size != (3 if aperiodic_mode == "knee" else 2) or not np.isfinite(ap).all():
                raise ValueError("invalid_aperiodic_fit")
            if aperiodic_mode == "knee":
                offset, knee, exponent = float(ap[0]), float(ap[1]), float(ap[2])
            else:
                offset, knee, exponent = float(ap[0]), None, float(ap[1])
            r_sq = float(model.get_metrics("gof", "rsquared"))
            mae = float(model.get_metrics("error", "mae"))
            if not (math.isfinite(offset) and math.isfinite(exponent) and math.isfinite(r_sq) and math.isfinite(mae)):
                raise ValueError("non_finite_fit")

            orig = np.asarray(model.data.power_spectrum, dtype=np.float64)
            modeled = np.asarray(model.results.model.get_component("full", space="log"), dtype=np.float64)
            ap_fit = np.asarray(model.results.model.get_component("aperiodic", space="log"), dtype=np.float64)
            flat = orig - ap_fit

            detected_cfs_per_block, (ci_low, ci_high) = extract_block_peak_and_exponent_evidence(
                block_freqs,
                block_log10_list,
                idx,
                model_options=model_options,
                exponent=exponent,
                thresholds=thresholds,
                check_cancelled=check_cancelled,
            )
            valid_subwindow_count = len(detected_cfs_per_block)

            pks_fit = np.asarray(model.results.get_params("peak", version="fit"), dtype=np.float64)
            pks_converted = np.asarray(model.results.get_params("peak", version="converted"), dtype=np.float64)
            if pks_fit.ndim == 1 and pks_fit.size == 3:
                pks_fit = pks_fit.reshape(1, 3)
            if pks_converted.ndim == 1 and pks_converted.size == 3:
                pks_converted = pks_converted.reshape(1, 3)

            peak_list: list[SpecparamPeakResult] = []
            if pks_fit.ndim == 2 and pks_fit.shape[1] == 3:
                assigned = assign_block_peaks(pks_fit, detected_cfs_per_block)
                for peak_index, row in enumerate(pks_fit):
                    cf, fit_power, sigma = float(row[0]), float(row[1]), float(row[2])
                    if not (math.isfinite(cf) and math.isfinite(fit_power) and math.isfinite(sigma) and sigma > 0):
                        continue
                    converted_power = (
                        float(pks_converted[peak_index, 1])
                        if pks_converted.ndim == 2 and peak_index < pks_converted.shape[0]
                        else fit_power
                    )
                    band_name, color_hex = _classify_band(cf)
                    bw_hz = 2.0 * sigma
                    gauss = fit_power * np.exp(-((fit_freqs - cf) ** 2) / (2.0 * (sigma ** 2)))
                    pk_eval = validate_candidate_peak(
                        original_log10=orig,
                        modeled_log10=modeled,
                        center_freq_hz=cf,
                        power_log10=fit_power,
                        bandwidth_hz=bw_hz,
                        peak_width_min_hz=float(peak_width_min_hz),
                        peak_width_max_hz=float(peak_width_max_hz),
                        effective_duration_s=effective_duration_s,
                        signal_quality=signal_quality,
                        detected_cfs_per_block=assigned[peak_index],
                        min_duration_s=thresholds.exploratory_max_duration_s,
                        min_valid_subwindows=thresholds.min_valid_subwindows,
                        min_peak_to_residual_ratio=thresholds.min_peak_to_residual_ratio,
                        min_presence_ratio=thresholds.min_peak_presence_ratio,
                        max_cf_std_hz=thresholds.max_center_freq_std_hz,
                    )
                    peak_list.append(
                        SpecparamPeakResult(
                            band=band_name,
                            color_hex=color_hex,
                            center_freq_hz=cf,
                            power_log10=converted_power,
                            bandwidth_hz=bw_hz,
                            sigma_hz=sigma,
                            curve_log10=tuple(round(float(v), 5) for v in gauss),
                            peak_to_residual_ratio=pk_eval["peak_to_residual_ratio"],
                            peak_presence_ratio=pk_eval["peak_presence_ratio"],
                            center_frequency_std_hz=pk_eval["center_frequency_std_hz"],
                            valid_subwindow_count=pk_eval["valid_subwindow_count"],
                            temporal_stability=pk_eval["temporal_stability"],
                            quality_status=pk_eval["quality_status"],
                            quality_flags=pk_eval["quality_flags"],
                        )
                    )
            peak_list.sort(key=lambda item: item.center_freq_hz)

            tier = assess_four_tier_channel_quality(
                signal_quality=signal_quality,
                signal_flags=signal_flags,
                effective_duration_s=effective_duration_s,
                r_squared=r_sq,
                mae=mae, background_residual=flat[np.abs(modeled - ap_fit) <= thresholds.background_peak_limit],
                aperiodic_mode=aperiodic_mode,
                knee=knee,
                exponent=exponent,
                exponent_ci_low=ci_low,
                exponent_ci_high=ci_high,
                fit_freqs=fit_freqs,
                freq_min_hz=float(freq_min_hz),
                freq_max_hz=float(effective_max),
                valid_subwindow_count=valid_subwindow_count,
                peak_statuses=[pk.quality_status for pk in peak_list],
                max_n_peaks=int(max_n_peaks),
                thresholds=thresholds,
            )

            channel_results.append(
                SpecparamChannelResult(
                    channel=ch_name,
                    success=True,
                    reason=None,
                    offset=offset,
                    exponent=exponent,
                    knee=knee,
                    r_squared=r_sq,
                    mae=mae,
                    original_log10=tuple(round(float(v), 5) for v in orig),
                    modeled_log10=tuple(round(float(v), 5) for v in modeled),
                    aperiodic_log10=tuple(round(float(v), 5) for v in ap_fit),
                    flattened_log10=tuple(round(float(v), 5) for v in flat),
                    peaks=tuple(peak_list),
                    knee_freq_hz=tier["knee_freq_hz"],
                    exponent_ci_low=None if "knee_out_of_range" in tier["quality_flags"] else ci_low,
                    exponent_ci_high=None if "knee_out_of_range" in tier["quality_flags"] else ci_high,
                    quality_status=tier["quality_status"],
                    quality_flags=tier["quality_flags"],
                    signal_quality=signal_quality,
                    aperiodic_quality=tier["aperiodic_quality"],
                    periodic_quality=tier["periodic_quality"],
                    model_quality=tier["model_quality"],
                    reliable_peak_count=tier["reliable_peak_count"],
                    transient_peak_count=tier["transient_peak_count"],
                    valid_subwindow_count=valid_subwindow_count,
                )
            )
        except ResearchAnalysisCancelled:
            raise
        except Exception as exc:
            channel_results.append(
                _failed_channel(ch_name, "specparam_fit_failed", f"{type(exc).__name__}: {str(exc)[:240]}")
            )

    check_cancelled()
    if not any(item.success for item in channel_results):
        raise SpecparamUnavailableError("SPECPARAM_ALL_CHANNELS_FAILED", "所有通道的 FOOOF 频谱拟合均失败。")

    actual_fit_min = fit_freqs_out[0] if fit_freqs_out else float(freq_min_hz)
    actual_fit_max = fit_freqs_out[-1] if fit_freqs_out else float(effective_max)
    return SpecparamDecompositionResult(
        freqs_hz=fit_freqs_out,
        requested_freq_min_hz=float(freq_min_hz),
        requested_freq_max_hz=float(freq_max_hz),
        effective_freq_min_hz=actual_fit_min,
        effective_freq_max_hz=actual_fit_max,
        frequency_resolution_hz=freq_resolution_hz,
        effective_duration_s=effective_duration_s,
        aperiodic_mode=aperiodic_mode,
        clean_segment_count=clean_segments,
        total_segment_count=total_segments,
        welch_window_s=welch_window_s,
        channels=tuple(channel_results),
        warnings=tuple(warnings),
        thresholds=thresholds,
    )
