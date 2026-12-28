"""Offline preprocessing, Welch PSD, band integration, and spectrograms."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import os
from typing import Any

import numpy as np
from scipy import fft as scipy_fft, signal

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.quality.spectral import evaluate_spectral_window
from app.scientific.contracts.types import TransformPaddingEvidence


@dataclass(frozen=True)
class SpectralEstimate:
    freqs: np.ndarray
    psd: np.ndarray
    signal_quality: float
    clean_epochs: int
    total_epochs: int
    gate_failed: str | None
    rejected_reasons: tuple[str, ...] = ()
    evidence: dict[str, Any] = field(default_factory=dict)
    welch_segments_psd: np.ndarray | None = field(default=None, repr=False, compare=False)
    welch_segment_offsets_s: tuple[float, ...] = ()


def _gap_summary(checks: list[Any], values: np.ndarray | None = None, expected_samples: int | None = None) -> dict[str, Any]:
    if values is not None and values.ndim == 2:
        finite = np.isfinite(values).all(axis=1)
        non_finite_samples = int(np.count_nonzero(~finite))
        missing_samples = max((expected_samples or len(values)) - len(values), 0)
    else:
        missing_samples = int(sum(check.gap.missing_samples for check in checks))
        non_finite_samples = int(sum(check.gap.non_finite_samples for check in checks))
    return {
        "detected": any(check.gap.detected for check in checks),
        "policy": "reject",
        "missing_samples": missing_samples,
        "non_finite_samples": non_finite_samples,
        "imputed": False,
    }


def _spectral_evidence(checks: list[Any], *, transform_padding: TransformPaddingEvidence, values: np.ndarray | None = None, expected_samples: int | None = None) -> dict[str, Any]:
    peak_values = [check.peak_uv for check in checks if check.peak_uv is not None and np.isfinite(check.peak_uv)]
    peak_uv = max(peak_values) if peak_values else None
    threshold_uv = float(ANALYSIS_CONTRACT["artifact_peak_uv"])
    return {
        "schema_version": "spectral-window-evidence-v1",
        "welch": {
            "segment_s": float(ANALYSIS_CONTRACT["welch_segment_s"]),
            "segment_samples": expected_samples,
            "overlap_fraction": float(ANALYSIS_CONTRACT["welch_segment_overlap"]),
            "overlap_samples": None,
            "step_s": float(ANALYSIS_CONTRACT["welch_step_s"]),
            "window": str(ANALYSIS_CONTRACT["welch_window"]),
            "scaling": str(ANALYSIS_CONTRACT["welch_scaling"]),
        },
        "gap": _gap_summary(checks, values, expected_samples),
        "transform_padding": transform_padding.as_dict(),
        "amplitude": {
            "peak_uv": peak_uv,
            "threshold_uv": threshold_uv,
            "exceeded_uv": max(0.0, peak_uv - threshold_uv) if peak_uv is not None else None,
            "exceeded": peak_uv is not None and peak_uv > threshold_uv,
        },
    }


def default_scientific_workers() -> int:
    """Return bounded worker count for native multi-threaded DSP."""
    return min(8, max(2, (os.cpu_count() or 4) // 2))


def preprocess_offline(
    data: np.ndarray,
    sfreq: float,
    *,
    low_hz: float | None = None,
    high_hz: float | None = None,
    notch_hz: float | None = None,
    notch_q: float = 30.0,
) -> np.ndarray:
    """Apply optional zero-phase power-line notch and SOS bandpass filters."""
    values = np.asarray(data, dtype=float)
    if values.ndim != 2 or not len(values):
        raise ValueError("脑电数据必须是非空二维数组")
    default_low, default_high = (float(value) for value in ANALYSIS_CONTRACT["bandpass_hz"])
    low = default_low if low_hz is None else float(low_hz)
    high = default_high if high_hz is None else float(high_hz)
    if not np.isfinite(low) or not np.isfinite(high) or low <= 0.0 or high <= low:
        raise ValueError("PSD 预处理频率范围无效")
    if high >= float(sfreq) / 2:
        raise ValueError(f"分析高切必须低于奈奎斯特频率（{float(sfreq) / 2:g}Hz）")
    notch_coeffs: tuple[np.ndarray, np.ndarray] | None = None
    if notch_hz is not None:
        notch = float(notch_hz)
        if not np.isfinite(notch) or notch <= 0.0 or notch >= float(sfreq) / 2:
            raise ValueError("陷波频率必须位于 0 与奈奎斯特频率之间")
        if not np.isfinite(notch_q) or notch_q <= 0.0:
            raise ValueError("陷波质量因数必须为正数")
        notch_coeffs = signal.iirnotch(notch, float(notch_q), fs=float(sfreq))
    sos = signal.butter(
        int(ANALYSIS_CONTRACT["bandpass_prototype_order"]),
        [low, high], btype="bandpass", fs=float(sfreq), output="sos",
    )

    def _filter_1d(col: np.ndarray) -> np.ndarray:
        out = col
        if notch_coeffs is not None:
            try:
                out = signal.filtfilt(notch_coeffs[0], notch_coeffs[1], out, axis=0)
            except ValueError as exc:
                raise ValueError("记录太短，无法完成零相位陷波") from exc
        try:
            return signal.sosfiltfilt(sos, out, axis=0)
        except ValueError as exc:
            raise ValueError("记录太短，无法完成离线零相位滤波") from exc

    if values.shape[1] >= 2 and values.shape[0] >= 100_000:
        workers = min(default_scientific_workers(), values.shape[1])
        output = np.empty_like(values, dtype=np.float64)
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="eeg-filter") as pool:
            cols = [np.ascontiguousarray(values[:, idx], dtype=np.float64) for idx in range(values.shape[1])]
            for idx, filtered in enumerate(pool.map(_filter_1d, cols)):
                output[:, idx] = filtered
        return output

    if notch_coeffs is not None:
        try:
            values = signal.filtfilt(notch_coeffs[0], notch_coeffs[1], values, axis=0)
        except ValueError as exc:
            raise ValueError("记录太短，无法完成零相位陷波") from exc
    try:
        return signal.sosfiltfilt(sos, values, axis=0)
    except ValueError as exc:
        raise ValueError("记录太短，无法完成离线零相位滤波") from exc


def welch_segments_psd(segments: np.ndarray, sfreq: float, *, workers: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Compute one-sided Welch PSD for a batch of segments with shape (S, N, C) -> (freqs, (S, C, F))."""
    seg = np.asarray(segments, dtype=np.float64)
    if seg.ndim != 3:
        raise ValueError("Batch Welch expects shape (segments, samples, channels)")
    segment_samples = seg.shape[1]
    contiguous = np.ascontiguousarray(np.transpose(seg, (0, 2, 1)), dtype=np.float64)
    with scipy_fft.set_workers(max(1, int(workers))):
        return signal.welch(
            contiguous,
            fs=float(sfreq),
            window=str(ANALYSIS_CONTRACT["welch_window"]),
            nperseg=segment_samples,
            noverlap=0,
            detrend="constant",
            scaling=str(ANALYSIS_CONTRACT["welch_scaling"]),
            axis=-1,
        )


def estimate_welch_psd(
    data: np.ndarray,
    sfreq: float,
    *,
    low_hz: float | None = None,
    high_hz: float | None = None,
    annotate_artifacts: bool = False,
    include_segments: bool = False,
) -> SpectralEstimate:
    """Average clean Welch segments, or finite artifact-bearing segments when explicitly annotated."""
    values = np.asarray(data, dtype=float)
    segment_samples = int(round(float(ANALYSIS_CONTRACT["welch_segment_s"]) * sfreq))
    overlap = float(ANALYSIS_CONTRACT["welch_segment_overlap"])
    overlap_samples = int(round(segment_samples * overlap))
    step = max(1, int(round(segment_samples * (1.0 - overlap))))
    bounds = range(0, max(0, len(values) - segment_samples + 1), step)
    segments = [values[start:start + segment_samples] for start in bounds]
    checks = [evaluate_spectral_window(item, segment_samples) for item in segments]
    clean_indexes = [index for index, check in enumerate(checks) if check.status == "clean"]
    clean = [segments[index] for index in clean_indexes]
    # Annotation retains artifacts, never missing or non-finite samples.
    accepted_indexes = (
        [index for index, check in enumerate(checks) if not check.gap.detected]
        if annotate_artifacts else clean_indexes
    )
    accepted = [segments[index] for index in accepted_indexes]
    rejected_reasons = tuple(dict.fromkeys(reason for check in checks for reason in check.reasons))
    if not segments:
        rejected_reasons = ("missing_samples",)
    quality = len(clean) / len(segments) if segments else 0.0
    minimum = float(ANALYSIS_CONTRACT["minimum_clean_epoch_ratio"])
    if not accepted or (not annotate_artifacts and quality < minimum):
        evidence = _spectral_evidence(
            checks,
            transform_padding=TransformPaddingEvidence(),
            values=values,
            expected_samples=segment_samples,
        )
        evidence["welch"]["overlap_samples"] = overlap_samples
        return SpectralEstimate(
            np.array([]), np.empty((values.shape[1], 0)), quality,
            len(clean), len(segments), "low_quality", rejected_reasons,
            evidence=evidence,
        )
    freqs, stacked_spectra = welch_segments_psd(np.stack(accepted, axis=0), sfreq)
    default_low, default_high = (float(value) for value in ANALYSIS_CONTRACT["bandpass_hz"])
    low = default_low if low_hz is None else float(low_hz)
    high = default_high if high_hz is None else float(high_hz)
    mask = (freqs >= low) & (freqs <= high)
    averaged = np.mean(stacked_spectra, axis=0)[:, mask]
    evidence = _spectral_evidence(
        checks,
        transform_padding=TransformPaddingEvidence(),
        values=values,
        expected_samples=segment_samples,
    )
    evidence["welch"]["overlap_samples"] = overlap_samples
    density = np.maximum(averaged, 1e-20)
    if annotate_artifacts:
        # A zero signal must not acquire synthetic power from the numerical floor.
        density[np.all(averaged == 0, axis=1)] = 0.0
    segment_psd = stacked_spectra[:, :, mask] if include_segments else None
    return SpectralEstimate(
        freqs[mask], density, quality,
        len(clean), len(segments), None, rejected_reasons,
        evidence=evidence,
        welch_segments_psd=segment_psd,
        welch_segment_offsets_s=(
            tuple(index * step / sfreq for index in accepted_indexes)
            if include_segments else ()
        ),
    )


def band_power(freqs: np.ndarray, psd: np.ndarray, low: float, high: float) -> np.ndarray | float:
    """Integrate a continuous band after linearly interpolating its edges."""
    x = np.asarray(freqs, dtype=float)
    values = np.asarray(psd, dtype=float)
    if x.ndim != 1 or values.shape[-1] != len(x) or len(x) < 2:
        raise ValueError("PSD 与频率轴形状不匹配")
    if not np.all(np.diff(x) > 0) or low >= high or low < x[0] or high > x[-1]:
        raise ValueError("频段边界无效或超出频率轴")
    i0 = int(np.searchsorted(x, low, side="left"))
    i1 = int(np.searchsorted(x, high, side="left"))
    if i0 < len(x) and i1 < len(x) and x[i0] == low and x[i1] == high:
        result = np.trapezoid(values[..., i0:i1 + 1], x[i0:i1 + 1], axis=-1)
        return float(result) if np.ndim(result) == 0 else result
    interior = (x > low) & (x < high)
    integration_freqs = np.concatenate(([low], x[interior], [high]))
    flat = values.reshape((-1, len(x)))
    integration_values = np.vstack([np.interp(integration_freqs, x, row) for row in flat])
    result = np.trapezoid(integration_values, integration_freqs, axis=-1)
    result = result.reshape(values.shape[:-1])
    return float(result) if np.ndim(result) == 0 else result


def estimate_spectrogram(data: np.ndarray, sfreq: float, *, low_hz: float = 1.0, high_hz: float = 30.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute a 4 s Hann spectrogram with 1 s steps; output is V²/Hz."""
    values = np.asarray(data, dtype=float)
    segment_samples = int(round(4.0 * sfreq))
    step_samples = int(round(1.0 * sfreq))
    if values.ndim != 2 or len(values) < segment_samples:
        raise ValueError("时频图至少需要 4 秒数据")
    frames = [values[start:start + segment_samples] for start in range(0, len(values) - segment_samples + 1, step_samples)]
    window = signal.get_window("hann", segment_samples)
    freqs = np.fft.rfftfreq(segment_samples, 1.0 / sfreq)
    spectra = []
    for frame in frames:
        centered = frame - np.mean(frame, axis=0, keepdims=True)
        transformed = np.fft.rfft(centered * window[:, None], axis=0)
        density = np.abs(transformed) ** 2 / (sfreq * np.sum(window ** 2))
        density[1:-1 if segment_samples % 2 == 0 else None] *= 2.0
        spectra.append(density.T)
    if low_hz < 0.0 or high_hz <= low_hz or high_hz >= sfreq / 2.0:
        raise ValueError("时频分析频率范围无效或超出奈奎斯特频率")
    mask = (freqs >= low_hz) & (freqs <= high_hz)
    if not np.any(mask):
        raise ValueError("时频分析频率范围没有可用频率点")
    starts = np.arange(0, len(values) - segment_samples + 1, step_samples, dtype=float)
    centers = (starts + segment_samples / 2.0) / sfreq
    return centers, freqs[mask], np.stack(spectra)[:, :, mask]


def estimate_spectrogram_with_quality(data: np.ndarray, sfreq: float, *, low_hz: float = 1.0, high_hz: float = 30.0) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[dict[str, object]]]:
    """Return spectrogram power and one quality record for every time window."""
    from .spectral_segment_quality import _evaluate_segment_quality_batch

    values = np.asarray(data, dtype=float)
    segment_samples = int(round(4.0 * sfreq))
    step_samples = int(round(1.0 * sfreq))
    if values.ndim != 2 or len(values) < segment_samples:
        raise ValueError("时频图至少需要 4 秒数据")
    if low_hz < 0.0 or high_hz <= low_hz or high_hz >= sfreq / 2.0:
        raise ValueError("时频分析频率范围无效或超出奈奎斯特频率")
    starts = np.arange(0, len(values) - segment_samples + 1, step_samples, dtype=int)
    strided = np.swapaxes(np.lib.stride_tricks.sliding_window_view(values, segment_samples, axis=0)[starts], 1, 2)
    artifact_peak_uv = float(ANALYSIS_CONTRACT["artifact_peak_uv"])
    flatline_ptp_uv = float(ANALYSIS_CONTRACT["flatline_peak_to_peak_uv"])
    (
        safe_segments, seg_all_finite, seg_peak_uv, seg_amp_bad,
        seg_flatline, seg_clipping, seg_clean, _, _,
    ) = _evaluate_segment_quality_batch(strided, artifact_peak_uv, flatline_ptp_uv)

    full_freqs = np.fft.rfftfreq(segment_samples, 1.0 / sfreq)
    output_mask = (full_freqs >= low_hz) & (full_freqs <= high_hz)
    if not np.any(output_mask):
        raise ValueError("时频分析频率范围没有可用频率点")
    freqs = full_freqs[output_mask]

    # Keep STFT's historical NumPy FFT operation order separate from Welch PSD.
    centered = safe_segments - np.mean(safe_segments, axis=1, keepdims=True)
    centered = centered - np.mean(centered, axis=1, keepdims=True)
    window = signal.get_window("hann", segment_samples)
    transformed = np.fft.rfft(centered * window[None, :, None], axis=1)
    density = np.abs(transformed) ** 2 / (sfreq * np.sum(window ** 2))
    density[:, 1:-1 if segment_samples % 2 == 0 else None, :] *= 2.0
    band_psd = np.swapaxes(density[:, output_mask, :], 1, 2)
    strict_finite = seg_all_finite.all(axis=1)
    strict_clean = seg_clean.all(axis=1)
    strict_amp = np.any(seg_amp_bad, axis=1)
    strict_flat = np.any(seg_flatline, axis=1)
    strict_clip = np.any(seg_clipping, axis=1)
    strict_peak = np.where(strict_finite, np.max(seg_peak_uv, axis=1), np.nan)
    spectra = np.where(strict_clean[:, None, None], band_psd, np.nan)
    pad_ev = TransformPaddingEvidence().as_dict()
    quality: list[dict[str, object]] = []
    for idx, start in enumerate(starts):
        start_f = float(start)
        center = (start_f + segment_samples / 2.0) / sfreq
        is_fin = bool(strict_finite[idx])
        if not is_fin:
            reasons: list[str] = ["non_finite"]
            non_fin = int(np.count_nonzero(~np.isfinite(values[int(start):int(start) + segment_samples]).all(axis=1)))
            peak_uv = None
        else:
            reasons = []
            if strict_amp[idx]:
                reasons.append("amplitude_threshold")
            if strict_flat[idx]:
                reasons.append("flatline")
            if strict_clip[idx]:
                reasons.append("clipping")
            non_fin = 0
            peak_uv = float(strict_peak[idx])
        quality.append({
            "center_s": center,
            "start_s": start_f / sfreq,
            "end_s": (start_f + segment_samples) / sfreq,
            "status": "clean" if not reasons else "bad",
            "reason": reasons[0] if reasons else None,
            "reasons": reasons,
            "peak_uv": peak_uv,
            "gap": {"detected": not is_fin, "policy": "reject", "missing_samples": 0, "non_finite_samples": non_fin, "imputed": False},
            "transform_padding": pad_ev,
        })
    centers = np.asarray([item["center_s"] for item in quality], dtype=float)
    return centers, freqs, spectra, quality
