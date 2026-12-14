"""FOOOF / specparam periodic + aperiodic EEG spectrum decomposition engine."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal, Sequence

import numpy as np
from specparam import SpectralModel

from app.scientific.primitives.specparam_quality import (
    assess_channel_quality,
    assess_peak_reliability,
)

SPECPARAM_PANEL_ALGORITHM_VERSION = "specparam-decompose-v2"
MIN_CLEAN_SEGMENTS = 2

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
    snr: float | None = None
    subwindow_stability: float | None = None
    quality_status: str = "reliable"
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
    quality_status: str = "valid"
    quality_flags: tuple[str, ...] = ()
    signal_quality: str = "valid"
    aperiodic_quality: str = "valid"
    reliable_peak_count: int = 0
    diagnostic: str | None = None


@dataclass(frozen=True)
class SpecparamDecompositionResult:
    freqs_hz: tuple[float, ...]
    freq_min_hz: float
    freq_max_hz: float
    aperiodic_mode: str
    clean_segment_count: int
    total_segment_count: int
    welch_window_s: float
    channels: tuple[SpecparamChannelResult, ...]
    warnings: tuple[str, ...]


def _classify_band(center_freq_hz: float) -> tuple[str, str]:
    for name, lo, hi, color in _BAND_RULES:
        if lo <= center_freq_hz < hi:
            return name, color
    return "Gamma", "#EC4899"


def _build_bad_sample_mask(
    n_samples: int,
    values_v: np.ndarray,
    bad_intervals_samples: Sequence[tuple[int, int]],
) -> np.ndarray:
    bad_mask = ~np.all(np.isfinite(values_v), axis=1)
    for start, end in bad_intervals_samples:
        s = max(0, int(start))
        e = min(n_samples, int(end))
        if e > s:
            bad_mask[s:e] = True
    return bad_mask


def _compute_clean_welch_psd_uv2(
    values_v: np.ndarray,
    sfreq: float,
    bad_mask: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray | None, int, int, float]:
    n_samples, n_channels = values_v.shape
    duration_s = n_samples / sfreq
    win_s = 4.0 if duration_s >= 8.0 else 2.0
    nperseg = max(64, int(round(win_s * sfreq)))
    if nperseg > n_samples:
        raise SpecparamUnavailableError("INSUFFICIENT_WINDOW_DURATION", "有效数据长度不足以计算 Welch 功率谱。")
    step = max(1, nperseg // 2)

    window = np.hanning(nperseg).astype(np.float64)
    scale = 1.0 / (sfreq * float(np.sum(window ** 2)))
    freqs = np.fft.rfftfreq(nperseg, d=1.0 / sfreq)

    psd_acc = np.zeros((n_channels, freqs.size), dtype=np.float64)
    even_acc = np.zeros((n_channels, freqs.size), dtype=np.float64)
    odd_acc = np.zeros((n_channels, freqs.size), dtype=np.float64)
    total_segments = 0
    clean_segments = 0
    even_count = 0
    odd_count = 0

    for start in range(0, n_samples - nperseg + 1, step):
        total_segments += 1
        end = start + nperseg
        if np.any(bad_mask[start:end]):
            continue
        seg = values_v[start:end, :]
        seg_centered = seg - np.mean(seg, axis=0, keepdims=True)
        tapered = seg_centered * window[:, None]
        fft_vals = np.fft.rfft(tapered, axis=0)
        power = (np.abs(fft_vals) ** 2) * scale
        if nperseg % 2 == 0:
            power[1:-1, :] *= 2.0
        else:
            power[1:, :] *= 2.0
        power_t = power.T
        psd_acc += power_t
        if clean_segments % 2 == 0:
            even_acc += power_t
            even_count += 1
        else:
            odd_acc += power_t
            odd_count += 1
        clean_segments += 1

    if clean_segments < MIN_CLEAN_SEGMENTS:
        raise SpecparamUnavailableError(
            "INSUFFICIENT_CLEAN_DATA",
            f"剔除坏段后仅剩 {clean_segments} 个清洁 Welch 分段（至少需要 {MIN_CLEAN_SEGMENTS} 个），无法稳定拟合 1/f 谱。",
        )

    psd_uv2 = (psd_acc / float(clean_segments)) * 1e12
    half_a = (even_acc / float(even_count)) * 1e12 if even_count >= 2 and odd_count >= 2 else None
    half_b = (odd_acc / float(odd_count)) * 1e12 if even_count >= 2 and odd_count >= 2 else None
    return freqs, psd_uv2, half_a, half_b, clean_segments, total_segments, float(nperseg / sfreq)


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
) -> SpecparamDecompositionResult:
    """Compute clean Welch PSD and fit specparam periodic + aperiodic model per channel."""
    data = np.asarray(values_v, dtype=np.float64)
    if data.ndim != 2 or data.shape[1] != len(channels) or data.shape[1] == 0:
        raise ValueError("输入信号维度与通道列表不匹配")

    rate = float(sfreq)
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
            warnings.append(
                f"拟合高频上限已自动限制至 {effective_max:.1f} Hz，以避开 {float(notch_hz):.0f} Hz 陷波凹坑。"
            )
    if effective_max <= float(freq_min_hz) + 4.0:
        raise SpecparamUnavailableError(
            "INVALID_FREQ_RANGE",
            f"有效拟合频段 [{freq_min_hz:.1f}, {effective_max:.1f}] Hz 过窄，无法拟合 1/f 模型。",
        )

    bad_mask = _build_bad_sample_mask(data.shape[0], data, bad_intervals_samples)
    freqs, psd_uv2, half_a_uv2, half_b_uv2, clean_segments, total_segments, welch_window_s = _compute_clean_welch_psd_uv2(
        data, rate, bad_mask
    )

    fit_freqs_out: tuple[float, ...] = ()
    channel_results: list[SpecparamChannelResult] = []
    for idx, ch_name in enumerate(channels):
        spectrum = np.maximum(psd_uv2[idx], 1e-12)
        if not np.any(spectrum > 1e-11):
            channel_results.append(
                SpecparamChannelResult(
                    channel=ch_name, success=False, reason="flat_or_zero_spectrum",
                    offset=None, exponent=None, knee=None, r_squared=None, mae=None,
                    original_log10=(), modeled_log10=(), aperiodic_log10=(), flattened_log10=(), peaks=(),
                    quality_status="invalid", quality_flags=("flat_or_zero_spectrum",),
                    signal_quality="invalid", aperiodic_quality="invalid", reliable_peak_count=0,
                )
            )
            continue

        model = SpectralModel(
            aperiodic_mode=aperiodic_mode,
            periodic_mode="gaussian",
            peak_width_limits=[float(peak_width_min_hz), float(peak_width_max_hz)],
            max_n_peaks=int(max_n_peaks),
            min_peak_height=float(min_peak_height),
            peak_threshold=float(peak_threshold),
            verbose=False,
        )
        try:
            model.fit(freqs, spectrum, [float(freq_min_hz), float(effective_max)])
            fit_freqs = np.asarray(model.data.freqs, dtype=np.float64)
            if not fit_freqs_out and fit_freqs.size > 0:
                fit_freqs_out = tuple(round(float(f), 4) for f in fit_freqs)

            ap = np.asarray(model.results.get_params("aperiodic", version="fit"), dtype=np.float64)
            if aperiodic_mode == "knee" and ap.size >= 3:
                offset, knee, exponent = float(ap[0]), float(ap[1]), float(ap[2])
            else:
                offset, knee, exponent = float(ap[0]), None, float(ap[1])
            r_sq = float(model.get_metrics("gof", "rsquared"))
            mae = float(model.get_metrics("error", "mae"))
            if not (math.isfinite(offset) and math.isfinite(exponent) and math.isfinite(r_sq) and math.isfinite(mae)):
                raise ValueError("non_finite_fit")
            if knee is not None and not math.isfinite(knee):
                knee = None

            orig = np.asarray(model.data.power_spectrum, dtype=np.float64)
            modeled = np.asarray(model.results.model.get_component("full", space="log"), dtype=np.float64)
            ap_fit = np.asarray(model.results.model.get_component("aperiodic", space="log"), dtype=np.float64)
            flat = orig - ap_fit

            pks_fit = np.asarray(model.results.get_params("peak", version="fit"), dtype=np.float64)
            pks_converted = np.asarray(model.results.get_params("peak", version="converted"), dtype=np.float64)
            if pks_fit.ndim == 1 and pks_fit.size == 3:
                pks_fit = pks_fit.reshape(1, 3)
            if pks_converted.ndim == 1 and pks_converted.size == 3:
                pks_converted = pks_converted.reshape(1, 3)
            freq_mask = (freqs >= float(freq_min_hz)) & (freqs <= float(effective_max))
            half_a_log10 = np.log10(np.maximum(half_a_uv2[idx][freq_mask], 1e-12)) if half_a_uv2 is not None else None
            half_b_log10 = np.log10(np.maximum(half_b_uv2[idx][freq_mask], 1e-12)) if half_b_uv2 is not None else None

            peak_list: list[SpecparamPeakResult] = []
            if pks_fit.ndim == 2 and pks_fit.shape[1] == 3:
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
                    snr, stability, pk_status, pk_flags = assess_peak_reliability(
                        fit_freqs=fit_freqs,
                        original_log10=orig,
                        modeled_log10=modeled,
                        center_freq_hz=cf,
                        power_log10=converted_power,
                        bandwidth_hz=bw_hz,
                        peak_width_min_hz=float(peak_width_min_hz),
                        peak_width_max_hz=float(peak_width_max_hz),
                        half_a_log10=half_a_log10,
                        half_b_log10=half_b_log10,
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
                            snr=round(snr, 2),
                            subwindow_stability=None if stability is None else round(stability, 3),
                            quality_status=pk_status,
                            quality_flags=pk_flags,
                        )
                    )
            peak_list.sort(key=lambda item: item.center_freq_hz)

            signal_quality, aperiodic_quality, channel_status, knee_freq_hz, quality_flags = assess_channel_quality(
                clean_segments=clean_segments,
                r_squared=r_sq,
                aperiodic_mode=aperiodic_mode,
                knee=knee,
                exponent=exponent,
                fit_freqs=fit_freqs,
                freq_min_hz=float(freq_min_hz),
                freq_max_hz=float(effective_max),
                peak_count=len(peak_list),
                max_n_peaks=int(max_n_peaks),
            )
            reliable_peak_count = sum(1 for pk in peak_list if pk.quality_status == "reliable")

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
                    knee_freq_hz=knee_freq_hz,
                    quality_status=channel_status,
                    quality_flags=quality_flags,
                    signal_quality=signal_quality,
                    aperiodic_quality=aperiodic_quality,
                    reliable_peak_count=reliable_peak_count,
                )
            )
        except Exception as exc:
            channel_results.append(
                SpecparamChannelResult(
                    channel=ch_name, success=False, reason="specparam_fit_failed",
                    offset=None, exponent=None, knee=None, r_squared=None, mae=None,
                    original_log10=(), modeled_log10=(), aperiodic_log10=(), flattened_log10=(), peaks=(),
                    quality_status="invalid", quality_flags=("specparam_fit_failed",),
                    signal_quality="invalid", aperiodic_quality="invalid", reliable_peak_count=0,
                    diagnostic=f"{type(exc).__name__}: {str(exc)[:240]}",
                )
            )

    if not any(item.success for item in channel_results):
        raise SpecparamUnavailableError("SPECPARAM_ALL_CHANNELS_FAILED", "所有通道的 FOOOF 频谱拟合均失败。")

    actual_fit_min = fit_freqs_out[0] if fit_freqs_out else float(freq_min_hz)
    actual_fit_max = fit_freqs_out[-1] if fit_freqs_out else float(effective_max)
    return SpecparamDecompositionResult(
        freqs_hz=fit_freqs_out,
        freq_min_hz=actual_fit_min,
        freq_max_hz=actual_fit_max,
        aperiodic_mode=aperiodic_mode,
        clean_segment_count=clean_segments,
        total_segment_count=total_segments,
        welch_window_s=welch_window_s,
        channels=tuple(channel_results),
        warnings=tuple(warnings),
    )
