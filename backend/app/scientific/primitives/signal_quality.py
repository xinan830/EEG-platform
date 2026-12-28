"""Pure scientific primitives for EEG Signal Quality Assessment Center (G2)."""

from __future__ import annotations

import math
from typing import Any, Callable, Sequence

import numpy as np
from .quality_spectrum import advisory_spectrum, band_ratio, finite_spectrum, line_metrics, window_line_metrics
from .quality_comparison import paired_changes, rms_uv

from app.scientific.primitives.signal_quality_dictionary import (
    BRIDGING_CORR_THRESHOLD,
    EMG_HIGH_FREQ_RATIO_THRESHOLD,
    EOG_DELTA_RATIO_THRESHOLD,
    FLATLINE_STD_THRESHOLD_UV,
    LINE_NOISE_SEVERE_DB,
    LINE_NOISE_WARNING_DB,
    PTP_ANOMALY_THRESHOLD_UV,
    SIGNAL_QUALITY_ALGORITHM_VERSION,
    SIGNAL_QUALITY_METRIC_DICTIONARY,
    THRESHOLD_VERSION,
)


def compute_union_mask(length: int, intervals: Sequence[tuple[int, int]]) -> np.ndarray:
    """Return boolean mask of the union of half-open [start, end) intervals without double-counting."""
    mask = np.zeros(max(0, int(length)), dtype=bool)
    for start, end in intervals:
        s = max(0, int(start))
        e = min(len(mask), int(end))
        if e > s:
            mask[s:e] = True
    return mask


def compute_line_noise_50hz_db(
    signal_v: np.ndarray,
    sfreq_hz: float,
    *,
    effective_lowpass_hz: float | None = None,
    window_s: float = 4.0,
    step_s: float = 2.0,
) -> tuple[float | None, str | None]:
    """Compute 10*log10(mean PSD[49-51] / mean PSD[46-48 U 52-54]) with strict band guards."""
    rate = float(sfreq_hz)
    if not math.isfinite(rate) or rate / 2.0 <= 54.0:
        return None, "SAMPLING_RATE_TOO_LOW"
    if effective_lowpass_hz is not None and float(effective_lowpass_hz) < 54.0:
        return None, "LOWPASS_TRUNCATES_LINE_BAND"

    nperseg = int(round(window_s * rate))
    noverlap = max(0, nperseg - max(1, int(round(step_s * rate))))
    arr = np.asarray(signal_v, dtype=np.float64)
    if arr.size < nperseg or nperseg < 16:
        return None, "INSUFFICIENT_SAMPLES"

    spectrum = finite_spectrum(arr, rate, nperseg, nperseg - noverlap)
    if spectrum is None:
        return None, "INSUFFICIENT_SAMPLES"
    freq, density = spectrum
    return line_metrics(freq, density[None, :])[0]


def compute_band_power_ratio(
    signal_v: np.ndarray,
    sfreq_hz: float,
    target_band: tuple[float, float],
    total_band: tuple[float, float],
    *,
    effective_lowpass_hz: float | None = None,
) -> tuple[float | None, str | None]:
    """Compute Welch band-power ratio for advisory EMG/EOG indicators on finite samples."""
    rate = float(sfreq_hz)
    spectrum = advisory_spectrum(np.asarray(signal_v, dtype=np.float64), rate)
    return band_ratio(spectrum, rate, target_band, total_band, effective_lowpass_hz)


def evaluate_channel_quality(
    raw_v: np.ndarray,
    proc_v: np.ndarray | None,
    sfreq_hz: float,
    *,
    start_sample: int,
    rejected_intervals_rel: Sequence[tuple[int, int]] = (),
    is_interpolated: bool = False,
    processed_lowpass_hz: float | None = None,
    has_dedicated_eog: bool = False,
    window_s: float = 4.0,
    step_s: float = 2.0,
    check_cancelled: Callable[[], None] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute per-channel summary metrics + time-window cells for raw and processed signals."""
    raw = np.asarray(raw_v, dtype=np.float64)
    n = int(raw.size)
    rate = float(sfreq_hz)
    raw_finite = np.isfinite(raw)
    rej_mask = compute_union_mask(n, rejected_intervals_rel)

    raw_valid = raw_finite
    if proc_v is not None:
        proc = np.asarray(proc_v, dtype=np.float64)
        proc_finite = np.isfinite(proc)
        proc_valid = proc_finite & (~rej_mask)
    else:
        proc = None
        proc_valid = np.zeros_like(raw_finite)  # excluded channels contribute no processed samples

    common_valid = raw_valid & proc_valid
    raw_avail_n = int(np.count_nonzero(raw_valid))
    missing_n = int(n - raw_avail_n)
    rejected_n = int(np.count_nonzero(raw_valid & rej_mask))
    eff_n = int(np.count_nonzero(proc_valid))
    interp_n = eff_n if is_interpolated else 0

    win_n = max(1, int(round(window_s * rate)))
    step_n = max(1, int(round(step_s * rate)))
    lines = window_line_metrics(raw, rate, win_n, step_n)
    proc_reason = ("NO_PROCESSED_COMPARISON" if proc is None else
                   "LOWPASS_TRUNCATES_LINE_BAND" if processed_lowpass_hz is not None and processed_lowpass_hz < 54
                   else None)
    after_lines = None if proc_reason else window_line_metrics(
        np.where(common_valid, proc, np.nan), rate, win_n, step_n)
    proc_flat_count = proc_window_count = 0

    cells: list[dict[str, Any]] = []
    flat_count = 0
    valid_win_count = 0
    max_ptp_raw = 0.0
    max_ptp_proc: float | None = None

    for w_idx, (line_db, line_reason) in enumerate(lines):
        if check_cancelled is not None and w_idx % 32 == 0:
            check_cancelled()
        s = w_idx * step_n
        e = min(n, s + win_n)
        seg_raw = raw[s:e]
        seg_raw_f = seg_raw[np.isfinite(seg_raw)]
        seg_cov = float(np.count_nonzero(proc_valid[s:e])) / float(max(1, e - s))
        seg_miss = float(np.count_nonzero(~raw_finite[s:e])) / float(max(1, e - s))
        raw_ptp = float((np.max(seg_raw_f) - np.min(seg_raw_f)) * 1e6) if seg_raw_f.size >= 2 else None
        raw_std = float(np.std(seg_raw_f) * 1e6) if seg_raw_f.size >= 2 else None
        is_flat = bool(raw_std is not None and raw_std < FLATLINE_STD_THRESHOLD_UV)
        if seg_raw_f.size >= 2:
            valid_win_count += 1
            if is_flat:
                flat_count += 1
            if raw_ptp is not None and raw_ptp > max_ptp_raw:
                max_ptp_raw = raw_ptp

        proc_ptp = proc_flat = proc_rms = None
        after_db, after_reason = (None, proc_reason) if after_lines is None else next(after_lines)
        common = common_valid[s:e]
        delta_rms, delta_ptp = paired_changes(seg_raw, None if proc is None else proc[s:e], common)
        comparison_reason = ("NO_PROCESSED_COMPARISON" if proc is None else
                             "INSUFFICIENT_SAMPLES" if delta_rms is None else None)
        if proc is not None:
            seg_p = proc[s:e]
            seg_pm = seg_p[proc_valid[s:e]]
            if seg_pm.size >= 2:
                proc_rms = rms_uv(seg_pm)
                proc_flat = bool(np.std(seg_pm) * 1e6 < FLATLINE_STD_THRESHOLD_UV)
                proc_flat_count += int(proc_flat)
                proc_window_count += 1
                proc_ptp = float((np.max(seg_pm) - np.min(seg_pm)) * 1e6)
                if max_ptp_proc is None or proc_ptp > max_ptp_proc:
                    max_ptp_proc = proc_ptp

        flags: list[str] = []
        if seg_miss > 0.0:
            flags.append("missing_samples")
        if is_flat:
            flags.append("flatline")
        if raw_ptp is not None and raw_ptp > PTP_ANOMALY_THRESHOLD_UV:
            flags.append("ptp_anomaly")
        if line_db is not None and line_db > LINE_NOISE_WARNING_DB:
            flags.append("line_noise_50hz")
        if np.any(rej_mask[s:e]):
            flags.append("rejected_segment")

        cells.append({
            "window_index": w_idx,
            "start_sample": int(start_sample + s),
            "end_sample": int(start_sample + e),
            "start_s": round((start_sample + s) / rate, 6),
            "end_s": round((start_sample + e) / rate, 6),
            "coverage_ratio": round(seg_cov, 6),
            "missing_ratio": round(seg_miss, 6),
            "flatline": is_flat if seg_raw_f.size >= 2 else None,
            "coverage_delta_pp": (seg_cov - (1 - seg_miss)) * 100,
            "raw_ptp_uv": round(raw_ptp, 4) if raw_ptp is not None else None,
            "processed_ptp_uv": round(proc_ptp, 4) if proc_ptp is not None else None,
            "raw_line_noise_db": round(line_db, 4) if line_db is not None else None,
            "raw_line_noise_reason": line_reason,
            "processed_line_noise_db": round(after_db, 4) if after_db is not None else None,
            "processed_line_noise_reason": after_reason,
            "line_noise_delta_db": round(after_db - line_db, 4)
            if after_db is not None and line_db is not None else None,
            "raw_rms_uv": rms_uv(seg_raw_f),
            "processed_rms_uv": proc_rms,
            "rms_delta_uv": delta_rms,
            "ptp_delta_uv": delta_ptp,
            "comparison_reason": comparison_reason,
            "processed_flatline": proc_flat,
            "processed_missing_ratio": float(np.mean(~proc_finite[s:e] & ~rej_mask[s:e])) if proc is not None else None,
            "rejected_ratio": float(np.mean(rej_mask[s:e] & raw_finite[s:e])),
            "raw_valid_samples": int(seg_raw_f.size),
            "processed_valid_samples": int(np.count_nonzero(proc_valid[s:e])),
            "common_valid_samples": int(np.count_nonzero(common)),
            "flags": flags,
        })

    raw_line_db, raw_line_reason = compute_line_noise_50hz_db(
        raw, rate, effective_lowpass_hz=None, window_s=window_s, step_s=step_s,
    )
    if proc is not None:
        proc_masked = np.where(common_valid, proc, np.nan)
        proc_line_db, proc_line_reason = compute_line_noise_50hz_db(
            proc_masked, rate, effective_lowpass_hz=processed_lowpass_hz, window_s=window_s, step_s=step_s,
        )
        if np.array_equal(common_valid, raw_finite):
            raw_common_line_db = raw_line_db
        else:
            raw_common_line_db, _ = compute_line_noise_50hz_db(
                np.where(common_valid, raw, np.nan), rate, window_s=window_s, step_s=step_s,
            )
    else:
        proc_line_db, proc_line_reason = None, "NO_PROCESSED_COMPARISON"
        raw_common_line_db = None

    spectrum = advisory_spectrum(raw, rate)
    emg_ratio, emg_reason = band_ratio(spectrum, rate, (30.0, 45.0), (1.0, 45.0))
    eog_ratio, eog_reason = band_ratio(spectrum, rate, (1.0, 4.0), (1.0, 45.0))
    eog_note = None if has_dedicated_eog else "缺少独立 EOG 参考通道，仅基于本导低频占比提示"

    summary = {
        "raw_rms_uv": rms_uv(raw[raw_valid]),
        "processed_missing_ratio": float(np.mean(~proc_finite & ~rej_mask)) if proc is not None else None,
        "rejected_ratio": rejected_n / max(1, n),
        "processed_rms_uv": rms_uv(proc[proc_valid]) if proc is not None else None,
        "rms_delta_uv": paired_changes(raw, proc, common_valid)[0],
        "raw_common_line_noise_db": raw_common_line_db,
        "processed_flatline_ratio": proc_flat_count / proc_window_count if proc_window_count else None,
        "raw_available_samples": raw_avail_n,
        "missing_samples": missing_n,
        "rejected_samples": rejected_n,
        "interpolated_samples": interp_n,
        "effective_samples": eff_n,
        "common_valid_samples": int(np.count_nonzero(common_valid)),
        "raw_available_duration_s": round(raw_avail_n / rate, 6),
        "rejected_duration_s": round(rejected_n / rate, 6),
        "interpolated_duration_s": round(interp_n / rate, 6),
        "effective_duration_s": round(eff_n / rate, 6),
        "effective_coverage_ratio": round(eff_n / float(max(1, n)), 6),
        "raw_coverage_ratio": round(raw_avail_n / float(max(1, n)), 6),
        "missing_ratio": round(missing_n / float(max(1, n)), 6),
        "flatline_ratio": round(flat_count / float(max(1, valid_win_count)), 6) if valid_win_count > 0 else None,
        "raw_max_ptp_uv": round(max_ptp_raw, 4) if valid_win_count > 0 else None,
        "processed_max_ptp_uv": round(max_ptp_proc, 4) if (max_ptp_proc is not None and eff_n >= 2) else None,
        "raw_line_noise_db": round(raw_line_db, 4) if raw_line_db is not None else None,
        "raw_line_noise_reason": raw_line_reason,
        "processed_line_noise_db": round(proc_line_db, 4) if proc_line_db is not None else None,
        "processed_line_noise_reason": proc_line_reason,
        "line_noise_delta_db": (
            round(proc_line_db - raw_common_line_db, 4)
            if (proc_line_db is not None and raw_common_line_db is not None)
            else None
        ),
        "suspected_emg": {
            "advisory_only": True,
            "value": round(emg_ratio, 4) if emg_ratio is not None else None,
            "flagged": bool(emg_ratio is not None and emg_ratio > EMG_HIGH_FREQ_RATIO_THRESHOLD),
            "unavailable_reason": emg_reason,
            "note": "未校准高频肌电占比提示，不自动剔除",
        },
        "suspected_eog": {
            "advisory_only": True,
            "value": round(eog_ratio, 4) if eog_ratio is not None else None,
            "flagged": bool(eog_ratio is not None and eog_ratio > EOG_DELTA_RATIO_THRESHOLD),
            "unavailable_reason": eog_reason,
            "note": eog_note or "低频眼电占比提示，不自动剔除",
        },
        "is_interpolated": bool(is_interpolated),
    }
    return summary, cells


def detect_suspected_bridging(
    raw_matrix_v: np.ndarray,
    channel_names: Sequence[str],
) -> dict[str, dict[str, Any]]:
    """Compute advisory high-correlation channel pairs (> 0.995) without auto-rejecting."""
    n_samples, n_ch = raw_matrix_v.shape
    out: dict[str, dict[str, Any]] = {}
    if n_ch < 2:
        for ch in channel_names:
            out[ch] = {"advisory_only": True, "max_r": None, "partner": None, "flagged": False,
                       "unavailable_reason": "INSUFFICIENT_CHANNELS", "note": "通道数不足"}
        return out
    finite_rows = np.all(np.isfinite(raw_matrix_v), axis=1)
    clean = raw_matrix_v[finite_rows]
    if clean.shape[0] < 64:
        for ch in channel_names:
            out[ch] = {"advisory_only": True, "max_r": None, "partner": None, "flagged": False,
                       "unavailable_reason": "INSUFFICIENT_SAMPLES", "note": "共同有限样本不足"}
        return out
    stds = np.std(clean, axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        corr = np.corrcoef(clean.T)
    for i, ch in enumerate(channel_names):
        if not math.isfinite(float(stds[i])) or stds[i] <= 1e-12:
            out[ch] = {"advisory_only": True, "max_r": None, "partner": None, "flagged": False,
                       "unavailable_reason": "FLAT_SIGNAL", "note": "平直信号无法评估桥接"}
            continue
        best_r = -1.0
        best_partner = None
        for j, other in enumerate(channel_names):
            if i == j:
                continue
            r = float(corr[i, j])
            if math.isfinite(r) and abs(r) > best_r:
                best_r = abs(r)
                best_partner = other
        flagged = bool(best_r >= BRIDGING_CORR_THRESHOLD and best_partner is not None)
        out[ch] = {
            "advisory_only": True,
            "max_r": round(best_r, 6) if best_r >= 0.0 else None,
            "partner": best_partner if flagged else None,
            "flagged": flagged,
            "unavailable_reason": None,
            "note": "仅基于时域相关系数提示疑似桥接，未经电极距离校准，不自动剔除",
        }
    return out
