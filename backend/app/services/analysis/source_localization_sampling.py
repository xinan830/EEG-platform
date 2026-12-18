"""Exact absolute-time window slicing, clean-run resampling, and frame sampling."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
from typing import Callable

import numpy as np
from scipy.signal import resample_poly

from app.scientific.primitives import SourceLocalizationUnavailableError


@dataclass(frozen=True)
class SampledTimeSlot:
    """Absolute-time frame slot before/after gap masking."""

    time_s: float
    actual_time_s: float | None
    sample_index: int
    available: bool
    valid_row_index: int | None = None
    reason: str | None = None


@dataclass(frozen=True)
class SampledSourceWindow:
    """Sparse display vectors reference the same clean runs used for the full-window summary."""

    slots: list[SampledTimeSlot]
    frame_vectors: list[np.ndarray]
    clean_runs: list[np.ndarray]
    effective_clean_samples_orig: int = 0
    clean_intervals: tuple[tuple[int, int], ...] = ()


def contiguous_true_runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Return half-open [start, end) intervals where mask is True."""
    runs: list[tuple[int, int]] = []
    idx = 0
    n = len(mask)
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


def validate_and_slice_window(
    total_samples: int,
    orig_sfreq: float,
    start_s: float,
    end_s: float,
) -> tuple[int, int, float, float]:
    """Enforce half-open [start_s, end_s) inside recording bounds with no pre-window bleed."""
    if total_samples <= 0 or not math.isfinite(orig_sfreq) or orig_sfreq <= 0.0:
        raise ValueError("录音采样率或总样本数无效。")
    duration_s = float(total_samples) / float(orig_sfreq)
    if start_s < 0.0 or end_s <= start_s:
        raise ValueError("分析时间窗必须满足 0 <= start_s < end_s。")
    if start_s >= duration_s or end_s > duration_s + 1e-6:
        raise ValueError(
            f"指定时间范围 [{start_s:.3f}, {end_s:.3f}) s 超出录音总时长 {duration_s:.3f} s。"
        )
    start_sample = max(0, int(math.ceil(start_s * orig_sfreq - 1e-9)))
    end_sample = min(total_samples, int(math.ceil(end_s * orig_sfreq - 1e-9)))
    if end_sample <= start_sample:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_TIME_RANGE_EMPTY",
            "指定时间范围未包含有效采样点。",
        )
    return start_sample, end_sample, start_sample / orig_sfreq, min(end_s, end_sample / orig_sfreq)


def compute_resampling_ratio(
    orig_sfreq: float,
    target_sfreq_hz: float | None,
    high_hz: float,
) -> tuple[int, int, float, bool]:
    """Compute rational up/down factors and enforce Nyquist coverage of high_hz."""
    if orig_sfreq <= 2.0 * high_hz:
        raise ValueError(f"原始采样率 {orig_sfreq:.2f} Hz 不足以覆盖高通上限 {high_hz:.2f} Hz。")
    if target_sfreq_hz is not None and target_sfreq_hz < orig_sfreq - 1e-9:
        frac = Fraction(target_sfreq_hz / orig_sfreq).limit_denominator(50)
        up, down = int(frac.numerator), int(frac.denominator)
        if up < 1 or down < 1:
            raise ValueError("重采样有理比无效。")
        effective_sfreq = float(orig_sfreq) * float(up) / float(down)
        if effective_sfreq <= 2.0 * high_hz:
            raise ValueError(
                f"重采样后采样率 {effective_sfreq:.2f} Hz 不足以覆盖声明通带上限 {high_hz:.2f} Hz。"
            )
        return up, down, effective_sfreq, True
    return 1, 1, float(orig_sfreq), False


def resample_clean_runs_and_sample_slots(
    sub_data: np.ndarray,
    valid_mask: np.ndarray,
    *,
    start_sample: int,
    end_sample: int,
    orig_sfreq: float,
    actual_start_s: float,
    actual_end_s: float,
    max_time_points: int,
    up: int,
    down: int,
    resampling_applied: bool,
    edge_trim_s: float = 0.0,
    min_clean_run_s: float = 0.0,
    left_boundary_is_gap: bool = True,
    right_boundary_is_gap: bool = True,
    padded_valid_mask: np.ndarray | None = None,
    pad_start: int | None = None,
    total_samples: int | None = None,
    check_cancelled: Callable[[], None] = lambda: None,
) -> SampledSourceWindow:
    """Resample each contiguous clean run independently and sample exact time slots."""
    min_run_samples = max(8, 2 * down) if resampling_applied else 1
    min_band_samples = int(math.ceil(min_clean_run_s * orig_sfreq)) if min_clean_run_s > 0.0 else 0
    trim_n = int(math.ceil(edge_trim_s * orig_sfreq)) if edge_trim_s > 0.0 else 0
    short_reason = (
        "CLEAN_RUN_TOO_SHORT_FOR_RESAMPLING"
        if edge_trim_s <= 0.0 and min_clean_run_s <= 0.0
        else "CLEAN_RUN_TOO_SHORT_FOR_BAND_FILTER"
    )
    n_window_samples = end_sample - start_sample
    resampled_runs: list[tuple[int, int, np.ndarray]] = []
    short_runs: list[tuple[int, int]] = []
    edge_guarded_ranges: list[tuple[int, int]] = []
    effective_clean_samples_orig = 0

    if padded_valid_mask is not None and pad_start is not None and total_samples is not None:
        pad_end = pad_start + len(padded_valid_mask)
        for rel_rs, rel_re in contiguous_true_runs(padded_valid_mask):
            check_cancelled()
            abs_rs, abs_re = pad_start + rel_rs, pad_start + rel_re
            ov_s, ov_e = max(start_sample, abs_rs), min(end_sample, abs_re)
            if ov_e <= ov_s:
                continue
            true_left = (abs_rs > pad_start) or (pad_start == 0)
            true_right = (abs_re < pad_end) or (pad_end == total_samples)
            if min_band_samples > 0 and true_left and true_right and (abs_re - abs_rs) < min_band_samples:
                short_runs.append((ov_s, ov_e))
                continue
            g_left = (abs_rs + trim_n) if true_left else abs_rs
            g_right = (abs_re - trim_n) if true_right else abs_re
            if g_right <= g_left:
                edge_guarded_ranges.append((ov_s, ov_e))
                continue
            eff_s, eff_e = max(start_sample, g_left), min(end_sample, g_right)
            if ov_s < min(ov_e, eff_s):
                edge_guarded_ranges.append((ov_s, min(ov_e, eff_s)))
            if max(ov_s, eff_e) < ov_e:
                edge_guarded_ranges.append((max(ov_s, eff_e), ov_e))
            if eff_e <= eff_s:
                continue
            if resampling_applied and (eff_e - eff_s) < min_run_samples:
                short_runs.append((eff_s, eff_e))
                continue
            chunk = sub_data[eff_s - start_sample : eff_e - start_sample]
            chunk_out = resample_poly(chunk, up, down, axis=0, padtype="line") if resampling_applied else chunk
            resampled_runs.append((eff_s, eff_e, chunk_out))
            effective_clean_samples_orig += eff_e - eff_s
    else:
        for rs, re in contiguous_true_runs(valid_mask):
            check_cancelled()
            abs_rs, abs_re = start_sample + rs, start_sample + re
            touches_left = (rs > 0) or left_boundary_is_gap
            touches_right = (re < n_window_samples) or right_boundary_is_gap
            eff_rs = rs + (trim_n if touches_left else 0)
            eff_re = re - (trim_n if touches_right else 0)
            if (
                (re - rs) < max(min_run_samples, min_band_samples)
                or eff_re <= eff_rs
                or (resampling_applied and (eff_re - eff_rs) < min_run_samples)
            ):
                short_runs.append((abs_rs, abs_re))
                continue
            if eff_rs > rs:
                edge_guarded_ranges.append((abs_rs, start_sample + eff_rs))
            if eff_re < re:
                edge_guarded_ranges.append((start_sample + eff_re, abs_re))
            chunk = sub_data[eff_rs:eff_re]
            chunk_out = resample_poly(chunk, up, down, axis=0, padtype="line") if resampling_applied else chunk
            resampled_runs.append((start_sample + eff_rs, start_sample + eff_re, chunk_out))
            effective_clean_samples_orig += eff_re - eff_rs
    effective_max_frames = min(int(max_time_points), n_window_samples)
    if effective_max_frames <= 1:
        frame_times = np.array([0.5 * (actual_start_s + actual_end_s)], dtype=np.float64)
    else:
        frame_times = np.linspace(actual_start_s, actual_end_s, effective_max_frames, endpoint=False)

    slots: list[SampledTimeSlot] = []
    valid_vectors: list[np.ndarray] = []
    seen_indices: set[int] = set()
    seen_output_samples: set[tuple[int, int]] = set()

    for t_s in frame_times:
        check_cancelled()
        target_sample = float(t_s) * orig_sfreq
        # Mask membership follows half-open sample cells, including fractional frame times.
        abs_idx = min(end_sample - 1, max(start_sample, math.floor(target_sample + 1e-9)))
        if abs_idx in seen_indices:
            continue
        seen_indices.add(abs_idx)

        rel_idx = abs_idx - start_sample
        if not bool(valid_mask[rel_idx]):
            slots.append(
                SampledTimeSlot(
                    time_s=float(t_s),
                    actual_time_s=None,
                    sample_index=abs_idx,
                    available=False,
                    reason="REJECTED_OR_NON_FINITE_GAP",
                )
            )
            continue

        if any(s_rs <= abs_idx < s_re for s_rs, s_re in short_runs):
            slots.append(
                SampledTimeSlot(
                    time_s=float(t_s),
                    actual_time_s=None,
                    sample_index=abs_idx,
                    available=False,
                    reason=short_reason,
                )
            )
            continue

        if any(g_rs <= abs_idx < g_re for g_rs, g_re in edge_guarded_ranges):
            slots.append(
                SampledTimeSlot(
                    time_s=float(t_s),
                    actual_time_s=None,
                    sample_index=abs_idx,
                    available=False,
                    reason="FILTER_EDGE_TRANSIENT_GUARD",
                )
            )
            continue

        matched_vec: np.ndarray | None = None
        actual_time_s: float | None = None
        duplicate_output = False
        for abs_rs, abs_re, chunk_out in resampled_runs:
            if abs_rs <= abs_idx < abs_re:
                delta_orig = target_sample - abs_rs
                if not resampling_applied:
                    abs_idx = min(abs_re - 1, max(abs_rs, round(target_sample)))
                    r_idx = abs_idx - abs_rs
                    actual_time_s = float(abs_idx) / float(orig_sfreq)
                else:
                    end_on_grid = (actual_end_s * orig_sfreq - abs_rs) * up / down
                    last_index = min(len(chunk_out) - 1, max(0, math.ceil(end_on_grid - 1e-9) - 1))
                    r_idx = min(last_index, max(0, round(delta_orig * up / down)))
                    # Each clean run restarts the polyphase grid. Use the chosen
                    # output point for both the file timestamp and nearest input index.
                    actual_sample = abs_rs + Fraction(r_idx * down, up)
                    abs_idx = min(abs_re - 1, round(actual_sample))
                    actual_time_s = float(actual_sample) / orig_sfreq
                output_sample = (abs_rs, r_idx)
                if output_sample in seen_output_samples:
                    duplicate_output = True
                    break
                seen_output_samples.add(output_sample)
                matched_vec = chunk_out[r_idx]
                break

        if duplicate_output:
            continue
        if matched_vec is None or not np.all(np.isfinite(matched_vec)):
            slots.append(
                SampledTimeSlot(
                    time_s=float(t_s),
                    actual_time_s=None,
                    sample_index=abs_idx,
                    available=False,
                    reason="REJECTED_OR_NON_FINITE_GAP",
                )
            )
        else:
            row_idx = len(valid_vectors)
            valid_vectors.append(matched_vec)
            slots.append(
                SampledTimeSlot(
                    time_s=float(t_s),
                    actual_time_s=actual_time_s,
                    sample_index=abs_idx,
                    available=True,
                    valid_row_index=row_idx,
                )
            )

    return SampledSourceWindow(
        slots, valid_vectors, [chunk for _, _, chunk in resampled_runs], effective_clean_samples_orig,
        tuple((left, right) for left, right, _ in resampled_runs),
    )
