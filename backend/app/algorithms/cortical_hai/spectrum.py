"""Time-based artifact masking and span-weighted Welch, without filtering."""

import numpy as np
from scipy.signal import welch

from app.scientific.electrodes.signals import ElectrodeSignalWindow


def clean_spans(clean: np.ndarray) -> list[tuple[int, int]]:
    edges = np.diff(np.r_[False, clean, False].astype(np.int8))
    return [(int(start), int(end)) for start, end in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))]


def absorb_short_spans(clean: np.ndarray, minimum_samples: int) -> np.ndarray:
    clean = clean.copy()
    for start, end in clean_spans(clean):
        if end - start < minimum_samples:
            clean[start:end] = False
    return clean


def role_clean_mask(source: ElectrodeSignalWindow, role: str) -> np.ndarray:
    """Reject 2 s amplitude blocks, including every virtual-source column (V)."""
    values = source.quality_sources(role)
    clean = np.ones(len(values), dtype=bool)
    block_samples = max(1, round(2 * source.sfreq_hz))
    for start in range(0, len(values), block_samples):
        stop = min(start + block_samples, len(values))
        block = values[start:stop]
        if not np.isfinite(block).all() or np.max(np.abs(block)) > 150e-6:
            clean[start:stop] = False
    return absorb_short_spans(clean, round(4 * source.sfreq_hz))


def clean_time_spectrum(
    values: np.ndarray, clean: np.ndarray, sfreq_hz: float,
) -> tuple[np.ndarray, np.ndarray, dict[str, object]]:
    """Average contiguous clean spans by covered samples, matching MNE omit.

    Input is sample-major V; output is channel-major V²/Hz on 1–30 Hz.
    The 75% gate measures time, not the count of overlapping Welch segments.
    """
    segment_samples = round(4 * sfreq_hz)
    overlap_samples = round(segment_samples * .5)
    clean = absorb_short_spans(clean, segment_samples)
    clean_samples = int(clean.sum())
    quality = {
        "clean_samples": clean_samples, "total_samples": len(clean),
        "clean_ratio": clean_samples / len(clean), "segment_count": 0,
        "reason": None,
    }
    frequencies = np.fft.rfftfreq(segment_samples, 1 / sfreq_hz)
    selected = (frequencies >= 1) & (frequencies <= 30)
    missing = np.full((values.shape[1], int(selected.sum())), np.nan)
    if quality["clean_ratio"] < .75:
        quality["reason"] = "low_quality"
        return frequencies[selected], missing, quality
    densities, weights = [], []
    step = segment_samples - overlap_samples
    for start, end in clean_spans(clean):
        _, psd = welch(
            values[start:end].T, fs=sfreq_hz, window="hann",
            nperseg=segment_samples, noverlap=overlap_samples,
            detrend="constant", scaling="density", axis=-1,
        )
        densities.append(psd[:, selected])
        weights.append(end - start - ((end - start - overlap_samples) % step))
        quality["segment_count"] += 1 + (end - start - segment_samples) // step
    if not densities:
        quality["reason"] = "insufficient_segments"
        return frequencies[selected], missing, quality
    return frequencies[selected], np.average(densities, axis=0, weights=weights), quality
