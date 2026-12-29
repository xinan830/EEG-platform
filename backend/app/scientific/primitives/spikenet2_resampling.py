"""Globally aligned segmented resampling for SpikeNet2 128 Hz window extraction.

Pure NumPy/SciPy module with zero service, API, persistence, or PyTorch dependencies.
Each contiguous clean segment is resampled with global rational phase alignment so
full-recording and chunked scans agree on every shared complete window.
"""

from __future__ import annotations

from fractions import Fraction
import math
from typing import Sequence

import numpy as np
from scipy.signal import butter, iirnotch, resample_poly, sosfiltfilt, tf2sos

from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_MODEL_SFREQ_HZ,
    SPIKENET2_WINDOW_SAMPLES,
    SpikeNet2GridWindow,
)

MIN_SPIKENET2_SOURCE_SFREQ_HZ = float(SPIKENET2_MODEL_SFREQ_HZ)
_MAX_RATIO_TERM = 1000
_KAISER_HALF_TAP_FACTOR = 10
_FILTER_CONTEXT_S = 20
_GAP_GUARD_S = 10


def resolve_spikenet2_resample_ratio(sfreq_hz: float) -> tuple[int, int]:
    """Return reduced integer ``(up, down)`` mapping ``sfreq_hz`` to exactly 128 Hz."""
    if not math.isfinite(sfreq_hz) or sfreq_hz <= 0.0:
        raise ValueError(f"SPIKENET2_SFREQ_INVALID: 采样率无效（{sfreq_hz} Hz）。")
    if sfreq_hz < MIN_SPIKENET2_SOURCE_SFREQ_HZ - 1e-9:
        raise ValueError(
            f"SPIKENET2_SFREQ_TOO_LOW: 采样率 {sfreq_hz:.2f} Hz 低于 SpikeNet2 要求（>= 128 Hz）。"
        )
    if abs(sfreq_hz - MIN_SPIKENET2_SOURCE_SFREQ_HZ) <= 1e-9:
        return (1, 1)
    frac = Fraction(SPIKENET2_MODEL_SFREQ_HZ) / Fraction(sfreq_hz).limit_denominator(10_000)
    up, down = int(frac.numerator), int(frac.denominator)
    effective = sfreq_hz * up / down
    if up < 1 or down < 1 or max(up, down) > _MAX_RATIO_TERM or abs(effective - SPIKENET2_MODEL_SFREQ_HZ) > 1e-3:
        raise ValueError(
            f"SPIKENET2_SFREQ_UNSUPPORTED: 采样率 {sfreq_hz:.4f} Hz 无法通过受支持的精确有理比转换至 128 Hz。"
        )
    return (up, down)


def resample_filter_half_raw_samples(sfreq_hz: float) -> int:
    """Strict interior filter half-support in original samples for boundary protection."""
    up, down = resolve_spikenet2_resample_ratio(sfreq_hz)
    if up == 1 and down == 1:
        return 0
    return int(math.ceil(_KAISER_HALF_TAP_FACTOR * max(up, down) / up))


def resample_filter_margin_raw_samples(sfreq_hz: float, *, bandpass_notch: bool = False) -> int:
    """Context margin (raw samples) to read on each side of a chunk, aligned to ``down``."""
    up, down = resolve_spikenet2_resample_ratio(sfreq_hz)
    if bandpass_notch:
        if sfreq_hz <= 140:
            raise ValueError("0.5–70 Hz 带通需要原始采样率高于 140 Hz。")
        return math.ceil(_FILTER_CONTEXT_S * sfreq_hz / down) * down
    if up == 1 and down == 1:
        return 0
    half_raw = resample_filter_half_raw_samples(sfreq_hz)
    # Use >= 1.5 s or 2x filter half-support, rounded up to a multiple of down for exact phase.
    min_raw = max(2 * half_raw, int(math.ceil(1.5 * sfreq_hz)), down)
    return int(((min_raw + down - 1) // down) * down)


def extract_aligned_128hz_windows_from_clean_run(
    raw_19_uv: np.ndarray,
    *,
    run_raw_start: int,
    sfreq_hz: float,
    target_windows: Sequence[SpikeNet2GridWindow],
    touches_recording_start: bool,
    touches_recording_end: bool,
    bandpass_notch: bool = False,
) -> dict[int, np.ndarray]:
    """Extract globally aligned (19, 128) µV windows from one contiguous clean segment.

    Windows touching an interior gap/chunk edge within the FIR filter half-support are
    omitted so contaminated transients are never scored.
    """
    if raw_19_uv.ndim != 2 or raw_19_uv.shape[0] != 19:
        raise ValueError(f"Expected (19, N) clean segment, got {raw_19_uv.shape}.")
    run_len = int(raw_19_uv.shape[1])
    if run_len <= 0 or not target_windows:
        return {}
    run_raw_end = run_raw_start + run_len
    up, down = resolve_spikenet2_resample_ratio(sfreq_hz)
    if bandpass_notch and sfreq_hz <= 140:
        raise ValueError("0.5–70 Hz 带通需要原始采样率高于 140 Hz。")

    if up == 1 and down == 1:
        extracted: dict[int, np.ndarray] = {}
        for win in target_windows:
            if win.grid_start_sample >= run_raw_start and win.grid_end_sample <= run_raw_end:
                lo = win.grid_start_sample - run_raw_start
                hi = win.grid_end_sample - run_raw_start
                extracted[win.window_index] = np.asarray(raw_19_uv[:, lo:hi], dtype=np.float64)
        return extracted

    anchor_raw = (run_raw_start // down) * down
    if anchor_raw >= run_raw_end:
        return {}
    anchor_grid = (anchor_raw // down) * up
    # Align by padding before the clean run, never discard real samples near a gap.
    half_raw = resample_filter_half_raw_samples(sfreq_hz)
    if bandpass_notch:
        half_raw += math.ceil(_GAP_GUARD_S * sfreq_hz)
    left_valid_raw = run_raw_start if touches_recording_start else run_raw_start + half_raw
    right_valid_raw = run_raw_end if touches_recording_end else run_raw_end - half_raw
    if right_valid_raw <= left_valid_raw:
        return {}

    eligible = [
        win for win in target_windows
        if win.raw_start_sample >= left_valid_raw
        and win.raw_end_sample <= right_valid_raw
        and win.grid_start_sample >= anchor_grid
    ]
    if not eligible:
        return {}

    if bandpass_notch:
        # Native-rate µV, zero-phase on each clean run before phase padding.
        # Odd reflection at file ends; never borrow context across gaps.
        band = butter(4, [0.5, 70.0], btype="bandpass", fs=sfreq_hz, output="sos")
        notch = tf2sos(*iirnotch(50.0, Q=30.0, fs=sfreq_hz))
        raw_19_uv = sosfiltfilt(band, raw_19_uv, axis=-1, padtype="odd")
        raw_19_uv = sosfiltfilt(notch, raw_19_uv, axis=-1, padtype="odd")
    segment = np.pad(raw_19_uv, ((0, 0), (run_raw_start - anchor_raw, 0)), mode="edge")
    resampled = resample_poly(segment, up, down, axis=-1, padtype="edge")
    resampled_len = int(resampled.shape[1])
    extracted = {}
    for win in eligible:
        g_lo = win.grid_start_sample - anchor_grid
        g_hi = g_lo + SPIKENET2_WINDOW_SAMPLES
        if g_lo < 0 or g_hi > resampled_len:
            continue
        extracted[win.window_index] = np.asarray(resampled[:, g_lo:g_hi], dtype=np.float64)
    return extracted
