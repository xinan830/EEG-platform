"""Welch helpers for quality metrics; windows never span a missing sample."""
import math

import numpy as np
from scipy.signal import welch


def finite_spectrum(signal, rate, size, step):
    """Weight each run by its count of complete Welch segments."""
    if size < 16 or signal.size < size:
        return None
    finite = np.isfinite(signal)
    if finite.all():
        return welch(signal, fs=rate, window="hann", nperseg=size, noverlap=size-step)
    edges = np.flatnonzero(np.diff(finite, prepend=False, append=False))
    total, weight = None, 0
    for left, right in edges.reshape(-1, 2):
        if right - left < size:
            continue
        count = 1 + (right - left - size) // step
        freq, density = welch(signal[left:right], fs=rate, window="hann", nperseg=size, noverlap=size-step)
        total = density * count if total is None else total + density * count
        weight += count
    return (freq, total / weight) if weight else None


def line_metrics(freq, density):
    line = (freq >= 49) & (freq <= 51)
    background = ((freq >= 46) & (freq <= 48)) | ((freq >= 52) & (freq <= 54))
    if not line.any() or not background.any():
        return [(None, "LOWPASS_TRUNCATES_LINE_BAND")] * len(density)
    peaks = density[:, line].mean(axis=1)
    bases = density[:, background].mean(axis=1)
    return [(float(10 * math.log10(float(p) / float(b))), None)
            if math.isfinite(p) and math.isfinite(b) and p > 0 and b > 0
            else (None, "NON_POSITIVE_POWER") for p, b in zip(peaks, bases)]


def window_line_metrics(raw, rate, size, step):
    """Yield one metric per display window, bounding FFT scratch space for long recordings."""
    if not raw.size:
        return
    if rate <= 108 or raw.size < size or size < 16:
        reason = "SAMPLING_RATE_TOO_LOW" if rate <= 108 else "INSUFFICIENT_SAMPLES"
        for _ in range(0, max(1, raw.size - size + 1), step):
            yield None, reason
        return
    windows = np.lib.stride_tricks.sliding_window_view(raw, size)[::step]
    chunk = max(1, min(64, 262144 // size))
    for offset in range(0, len(windows), chunk):
        block = windows[offset:offset + chunk]
        valid = np.isfinite(block).all(axis=1)
        metrics = iter(())
        if valid.any():
            freq, psd = welch(block if valid.all() else block[valid], fs=rate, window="hann",
                              nperseg=size, noverlap=0, axis=-1)
            metrics = iter(line_metrics(freq, psd))
        for ok in valid:
            yield next(metrics) if ok else (None, "INSUFFICIENT_SAMPLES")


def advisory_spectrum(signal, rate):
    size = int(round(2 * rate))
    return finite_spectrum(signal, rate, size, size - size // 2) if size >= 32 else None


def band_ratio(spectrum, rate, target_band, total_band, effective_lowpass_hz=None):
    upper = max(target_band[1], total_band[1])
    if effective_lowpass_hz is not None and effective_lowpass_hz < upper:
        return None, "LOWPASS_TRUNCATES_BAND"
    if rate / 2 <= upper:
        return None, "SAMPLING_RATE_TOO_LOW"
    if spectrum is None:
        return None, "INSUFFICIENT_SAMPLES"
    freqs, pxx = spectrum
    t_mask = (freqs >= target_band[0]) & (freqs <= target_band[1])
    tot_mask = (freqs >= total_band[0]) & (freqs <= total_band[1])
    if np.count_nonzero(t_mask) < 2 or np.count_nonzero(tot_mask) < 2:
        return None, "INSUFFICIENT_SAMPLES"
    trapz = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
    target_p = float(trapz(pxx[t_mask], freqs[t_mask]))
    total_p = float(trapz(pxx[tot_mask], freqs[tot_mask]))
    if not (math.isfinite(target_p) and math.isfinite(total_p) and total_p > 0 and target_p >= 0):
        return None, "NON_POSITIVE_POWER"
    return float(target_p / total_p), None
