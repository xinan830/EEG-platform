"""Non-overlapping time-block validation and exponent CI estimation for specparam."""

from __future__ import annotations

import math
from typing import Callable, Sequence

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.signal import find_peaks, get_window
from scipy.stats import t
from specparam import SpectralModel

from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled
from .specparam_quality import DEFAULT_QUALITY_THRESHOLDS, SpecparamQualityThresholds


def build_bad_sample_mask(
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


def compute_clean_welch_psd_uv2(
    values_v: np.ndarray,
    sfreq: float,
    bad_mask: np.ndarray,
    min_analysis_duration_s: float,
    check_cancelled: Callable[[], None] = lambda: None,
) -> tuple[np.ndarray, np.ndarray, int, int, int, float, float]:
    """Fixed 4s Hann window (50% overlap) with non-overlapping effective duration accounting."""
    n_samples, n_channels = values_v.shape
    covered_end = covered_samples = 0
    nperseg = max(64, int(round(4.0 * sfreq)))
    if nperseg > n_samples:
        raise ValueError("INSUFFICIENT_WINDOW_DURATION:录音片段不足 4 秒，无法计算 4 秒 Hann Welch 功率谱。")
    step = max(1, nperseg // 2)
    window = get_window("hann", nperseg).astype(np.float64)
    scale = 1.0 / (sfreq * float(np.sum(window ** 2)))
    freqs = np.fft.rfftfreq(nperseg, d=1.0 / sfreq)
    psd_acc = np.zeros((n_channels, freqs.size), dtype=np.float64)
    total_segments = 0
    clean_segments = 0
    for start in range(0, n_samples - nperseg + 1, step):
        check_cancelled()
        total_segments += 1
        end = start + nperseg
        if np.any(bad_mask[start:end]):
            continue
        # Count the union of accepted windows only. Gaps and unused tails carry no PSD evidence.
        covered_samples += end - max(covered_end, start)
        covered_end = end
        seg = values_v[start:end, :]
        seg_centered = seg - np.mean(seg, axis=0, keepdims=True)
        tapered = seg_centered * window[:, None]
        fft_vals = np.fft.rfft(tapered, axis=0)
        power = (np.abs(fft_vals) ** 2) * scale
        if nperseg % 2 == 0:
            power[1:-1, :] *= 2.0
        else:
            power[1:, :] *= 2.0
        psd_acc += power.T
        clean_segments += 1
    if clean_segments < 1:
        raise ValueError("INSUFFICIENT_CLEAN_DATA:剔除坏段后没有完整的 4 秒清洁 Welch 分段，无法拟合频谱。")
    effective_duration_s = covered_samples / float(sfreq)
    if effective_duration_s < min_analysis_duration_s:
        raise ValueError(f"INSUFFICIENT_CLEAN_DATA:有效 Welch 覆盖时长仅 {effective_duration_s:.2f} 秒。")
    psd_uv2 = (psd_acc / float(clean_segments)) * 1e12
    return freqs, psd_uv2, nperseg, clean_segments, total_segments, float(nperseg / sfreq), effective_duration_s


def compute_non_overlapping_block_spectra(
    values_v: np.ndarray,
    sfreq: float,
    bad_mask: np.ndarray,
    nperseg: int,
    freqs: np.ndarray,
    freq_min_hz: float,
    freq_max_hz: float,
    thresholds: SpecparamQualityThresholds = DEFAULT_QUALITY_THRESHOLDS,
    check_cancelled: Callable[[], None] = lambda: None,
) -> tuple[np.ndarray, list[np.ndarray]]:
    """Partition accepted 4 s windows on the original Welch grid into disjoint time blocks.

    Never join samples across gaps. Each block aggregates similar numbers of independent
    periodograms in linear power (µV²/Hz), retaining order before the log10 transform.
    """
    freq_mask = (freqs >= freq_min_hz) & (freqs <= freq_max_hz)
    block_freqs = freqs[freq_mask]
    starts = []
    next_free = 0
    for start in range(0, len(values_v) - nperseg + 1, nperseg // 2):
        check_cancelled()
        if start >= next_free and not bad_mask[start:start + nperseg].any():
            starts.append(start)
            next_free = start + nperseg
    count = min(thresholds.max_validation_blocks, len(starts))
    if count < thresholds.min_valid_subwindows or block_freqs.size < 6:
        return block_freqs, []
    window = get_window("hann", nperseg)
    scale = 1e12 / (sfreq * np.sum(window ** 2))
    blocks = []
    for group in np.array_split(starts, count):
        check_cancelled()
        power = np.zeros((values_v.shape[1], block_freqs.size))
        for start in group:
            check_cancelled()
            segment = values_v[start:start + nperseg]
            centered = segment - segment.mean(axis=0)
            fft = np.fft.rfft(centered * window[:, None], axis=0)
            # The requested fit band always excludes DC and Nyquist.
            power += (np.abs(fft[freq_mask]) ** 2).T * (2 * scale)
        blocks.append(np.log10(np.maximum(power / len(group), 1e-12)))
    return block_freqs, blocks


def exponent_interval(
    freqs: np.ndarray, spectra: list[np.ndarray], exponent: float, model_options: dict,
    min_blocks: int,
    check_cancelled: Callable[[], None] = lambda: None,
) -> tuple[float | None, float | None]:
    """Approximate 95% interval using a delete-one-block jackknife with the original model.

    The full Welch estimate is the center. Refit linear-power averages, never average dB.
    Temporal dependence and peak selection can affect coverage. Report no interval when
    a replicate fails or its knee is not identifiable within the observed band.
    """
    n = len(spectra)
    if n < max(3, min_blocks):
        return None, None
    powers = np.power(10.0, np.stack(spectra))
    estimates = []
    for omitted in range(n):
        check_cancelled()
        psd = np.delete(powers, omitted, axis=0).mean(axis=0)
        try:
            model = SpectralModel(**model_options)
            model.fit(freqs, psd)
            ap = np.asarray(model.results.get_params("aperiodic", version="fit"))
            is_knee = model_options["aperiodic_mode"] == "knee"
            if ap.size != (3 if is_knee else 2) or not np.isfinite(ap).all():
                return None, None
            if is_knee:
                if ap[1] <= 0 or ap[2] <= 0.1:
                    return None, None
                if not np.log(freqs[0]) <= np.log(ap[1]) / ap[2] <= np.log(freqs[-1]):
                    return None, None
            estimates.append(float(ap[-1]))
        except ResearchAnalysisCancelled:
            raise
        except Exception:
            # Third-party fit errors affect only the interval, never the primary estimate.
            return None, None
    se = np.std(estimates) * math.sqrt(n - 1)
    radius = float(t.ppf(0.975, n - 1) * se)
    if not math.isfinite(radius):
        return None, None
    return exponent - radius, exponent + radius


def _fit_linear_aperiodic_block(block_freqs: np.ndarray, block_log10: np.ndarray) -> tuple[float, np.ndarray]:
    """Fit fast robust 1/f linear background on one block's log10 PSD and return (exponent, flattened)."""
    log_f = np.log10(np.maximum(block_freqs, 1e-6))
    # Iterative trimmed regression to avoid strong peaks pulling up the 1/f line
    mask = np.ones(block_freqs.size, dtype=bool)
    slope, intercept = 0.0, float(np.median(block_log10))
    for _ in range(2):
        if np.sum(mask) < 4:
            break
        slope, intercept = np.polyfit(log_f[mask], block_log10[mask], 1)
        resid = block_log10 - (intercept + slope * log_f)
        mad = max(1.4826 * float(np.median(np.abs(resid))), 0.05)
        mask = resid <= 2.0 * mad
    ap_line = intercept + slope * log_f
    return float(-slope), block_log10 - ap_line


def extract_block_peak_and_exponent_evidence(
    block_freqs: np.ndarray,
    block_log10_list: Sequence[np.ndarray],
    channel_idx: int,
    *,
    model_options: dict,
    exponent: float,
    thresholds: SpecparamQualityThresholds,
    check_cancelled: Callable[[], None] = lambda: None,
) -> tuple[list[list[float]], tuple[float | None, float | None]]:
    """Independently detect local peaks and estimate exponent 95% CI across valid blocks."""
    if not block_log10_list or block_freqs.size < 6:
        return [], (None, None)

    spectra: list[np.ndarray] = []
    detected_cfs_per_block: list[list[float]] = []

    for blk in block_log10_list:
        check_cancelled()
        spec = blk[channel_idx]
        if not np.all(np.isfinite(spec)) or not np.any(spec > -11):
            continue
        spectra.append(spec)
        if model_options["aperiodic_mode"] == "knee":
            try:
                local = SpectralModel(**model_options)
                local.fit(block_freqs, np.power(10.0, spec))
                flat = spec - local.results.model.get_component("aperiodic", space="log")
                if not np.isfinite(flat).all():
                    continue
            except ResearchAnalysisCancelled:
                raise
            except Exception:
                continue  # Failed block fits cannot provide peak evidence.
        else:
            _, flat = _fit_linear_aperiodic_block(block_freqs, spec)

        mad = max(1.4826 * float(np.median(np.abs(flat - np.median(flat)))), 0.04)
        height_thresh = max(float(model_options["min_peak_height"]) * 0.75, 2.2 * mad)
        peak_indices, _ = find_peaks(flat, height=height_thresh, prominence=max(0.10, 1.5 * mad))
        detected_cfs_per_block.append([float(block_freqs[i]) for i in peak_indices])

    interval = exponent_interval(
        block_freqs, spectra, exponent, model_options, thresholds.min_valid_subwindows, check_cancelled,
    )
    return detected_cfs_per_block, interval


def assign_block_peaks(fitted: np.ndarray, blocks: Sequence[Sequence[float]]) -> list[list[list[float]]]:
    """Match each detection at most once per block, maximizing matches then minimizing Hz error."""
    assigned = [[[] for _ in blocks] for _ in fitted]
    valid = np.flatnonzero(np.isfinite(fitted).all(axis=1) & (fitted[:, 2] > 0))
    if not valid.size:
        return assigned
    centers = fitted[valid, 0, None]
    tolerance = np.maximum(0.75, fitted[valid, 2, None])  # fitted width is sigma
    unmatched = (len(valid) + 1) * tolerance.max()
    for index, detections in enumerate(blocks):
        if not len(detections):
            continue
        distance = np.abs(centers - np.asarray(detections)[None, :])
        rows, columns = linear_sum_assignment(np.where(distance <= tolerance, distance, unmatched))
        for row, column in zip(rows, columns, strict=True):
            if distance[row, column] <= tolerance[row, 0]:
                assigned[valid[row]][index].append(detections[column])
    return assigned


def validate_candidate_peak(
    *,
    original_log10: np.ndarray,
    modeled_log10: np.ndarray,
    center_freq_hz: float,
    power_log10: float,
    bandwidth_hz: float,
    peak_width_min_hz: float,
    peak_width_max_hz: float,
    effective_duration_s: float,
    signal_quality: str,
    detected_cfs_per_block: Sequence[Sequence[float]],
    min_duration_s: float = DEFAULT_QUALITY_THRESHOLDS.exploratory_max_duration_s,
    min_valid_subwindows: int = 3,
    min_peak_to_residual_ratio: float = 3.5,
    min_presence_ratio: float = 0.70,
    max_cf_std_hz: float = 1.0,
) -> dict[str, object]:
    """Classify candidate peak into reliable / transient / low_confidence / insufficient_data."""
    resid = np.asarray(original_log10, dtype=np.float64) - np.asarray(modeled_log10, dtype=np.float64)
    mad = float(np.median(np.abs(resid - np.median(resid)))) if resid.size > 0 else 0.0
    resid_scale = max(1.4826 * mad, 0.03)
    peak_to_residual = float(power_log10 / resid_scale) if math.isfinite(power_log10) else 0.0

    valid_subwindows = len(detected_cfs_per_block)
    tol_hz = max(0.75, 0.5 * float(bandwidth_hz))
    matched_cfs: list[float] = []
    for block_cfs in detected_cfs_per_block:
        candidates = [cf for cf in block_cfs if abs(cf - center_freq_hz) <= tol_hz]
        if candidates:
            best_cf = min(candidates, key=lambda cf: abs(cf - center_freq_hz))
            matched_cfs.append(best_cf)

    presence_ratio = float(len(matched_cfs) / valid_subwindows) if valid_subwindows > 0 else None
    cf_std_hz = float(np.std(matched_cfs, ddof=0)) if len(matched_cfs) >= 2 else None

    temporal_stability: float | None = None
    if valid_subwindows >= min_valid_subwindows and presence_ratio is not None and cf_std_hz is not None:
        temporal_stability = float(presence_ratio * math.exp(-cf_std_hz / max(max_cf_std_hz, 1e-6)))

    flags: list[str] = []
    if abs(bandwidth_hz - float(peak_width_min_hz)) < 0.05:
        flags.append("width_lower_bound")
    if abs(bandwidth_hz - float(peak_width_max_hz)) < 0.05:
        flags.append("width_upper_bound")
    if peak_to_residual < min_peak_to_residual_ratio:
        flags.append("low_peak_to_residual_ratio")

    if effective_duration_s < min_duration_s or valid_subwindows < min_valid_subwindows:
        flags.append("insufficient_subwindows")
        status = "insufficient_data"
    else:
        if presence_ratio is not None and presence_ratio < min_presence_ratio:
            flags.append("low_presence_ratio")
        if cf_std_hz is not None and cf_std_hz > max_cf_std_hz:
            flags.append("unstable_center_frequency")

        is_reliable = (
            signal_quality == "valid"
            and valid_subwindows >= min_valid_subwindows
            and peak_to_residual >= min_peak_to_residual_ratio
            and presence_ratio is not None
            and presence_ratio >= min_presence_ratio
            and cf_std_hz is not None
            and cf_std_hz <= max_cf_std_hz
            and temporal_stability is not None
        )
        if is_reliable:
            status = "reliable"
        elif (
            peak_to_residual >= min_peak_to_residual_ratio
            and presence_ratio is not None
            and 0.0 < presence_ratio < min_presence_ratio
        ):
            status = "transient"
        else:
            status = "low_confidence"

    return {
        "peak_to_residual_ratio": round(peak_to_residual, 2),
        "peak_presence_ratio": None if presence_ratio is None else round(presence_ratio, 3),
        "center_frequency_std_hz": None if cf_std_hz is None else round(cf_std_hz, 3),
        "valid_subwindow_count": valid_subwindows,
        "temporal_stability": None if temporal_stability is None else round(temporal_stability, 3),
        "quality_status": status,
        "quality_flags": tuple(flags),
    }
