"""Full-precision Tort MI and segment-preserving Monte Carlo inference (dimensionless)."""

from collections.abc import Callable, Sequence
import math

import numpy as np


def tort_modulation_index(phase_rad: np.ndarray, amplitude: np.ndarray, *, n_bins: int = 18
                          ) -> tuple[float | None, tuple[float, ...] | None, str | None]:
    """Return normalized KL divergence without rounding any value used in inference."""
    phase_rad, amplitude = np.asarray(phase_rad), np.asarray(amplitude)
    if phase_rad.ndim != 1 or amplitude.ndim != 1 or phase_rad.size != amplitude.size:
        raise ValueError("PAC_PHASE_AMPLITUDE_SHAPE_MISMATCH")
    if type(n_bins) is not int or n_bins < 2:
        raise ValueError("PAC_INVALID_PHASE_BINS")
    if phase_rad.size == 0:
        return None, None, "EMPTY_SAMPLES"
    if not (np.isfinite(phase_rad).all() and np.isfinite(amplitude).all()):
        return None, None, "NON_FINITE_SAMPLES"
    if np.any(amplitude < 0):
        raise ValueError("PAC_NEGATIVE_ENVELOPE")
    bins = np.clip(np.digitize(phase_rad, np.linspace(-math.pi, math.pi, n_bins + 1)) - 1, 0, n_bins - 1)
    counts = np.bincount(bins, minlength=n_bins)
    if np.any(counts == 0):
        return None, None, "SPARSE_PHASE_BINS"
    mean_amp = np.bincount(bins, weights=amplitude, minlength=n_bins) / counts
    total = float(mean_amp.sum())
    if not math.isfinite(total) or total <= 0:
        return None, None, "ZERO_ENVELOPE_POWER"
    probs = mean_amp / total
    nz = probs > 0
    mi = float(np.sum(probs[nz] * np.log(probs[nz] * n_bins)) / math.log(n_bins))
    return min(1.0, max(0.0, mi)), tuple(float(v) for v in probs), None


def benjamini_hochberg_fdr(p_values: Sequence[float]) -> list[float]:
    """BH-adjust empirical p values, preserving precision until display formatting."""
    if len(p_values) == 0:
        return []
    values = np.asarray(p_values, dtype=np.float64)
    if values.ndim != 1 or not np.isfinite(values).all() or np.any((values < 0) | (values > 1)):
        raise ValueError("PAC_INVALID_P_VALUES")
    order = np.argsort(values, kind="mergesort")
    adjusted = np.minimum.accumulate((values[order] * len(values) / np.arange(1, len(values) + 1))[::-1])[::-1]
    result = np.empty_like(values)
    result[order] = np.clip(adjusted, 0, 1)
    return result.tolist()


def surrogate_p_value(
    phase_segs: Sequence[np.ndarray], amp_segs: Sequence[np.ndarray], mi_obs: float, *, n_bins: int, n_surrogates: int,
    min_shift_samples: int, rng: np.random.Generator,
    check_cancelled: Callable[[], None] = lambda: None,
) -> tuple[float | None, str]:
    """Shift only within each segment; inability to test is distinct from non-significance."""
    if n_surrogates == 0:
        return None, "disabled"
    if not phase_segs or len(phase_segs) != len(amp_segs):
        return None, "insufficient_segment_length"
    bins_by_segment, counts_by_segment = [], []
    for phase, amplitude in zip(phase_segs, amp_segs, strict=True):
        check_cancelled()
        if len(phase) != len(amplitude) or len(phase) <= 2 * min_shift_samples:
            return None, "insufficient_segment_length"
        bins = np.clip(np.digitize(phase, np.linspace(-math.pi, math.pi, n_bins + 1)) - 1, 0, n_bins - 1)
        bins_by_segment.append(bins)
        counts_by_segment.append(np.bincount(bins, minlength=n_bins))
    counts = np.sum(counts_by_segment, axis=0)
    if np.any(counts == 0):
        return None, "sparse_phase_bins"
    exceedances = 0
    for _ in range(n_surrogates):
        check_cancelled()
        sums = np.zeros(n_bins)
        for bins, amplitude in zip(bins_by_segment, amp_segs, strict=True):
            shift = int(rng.integers(min_shift_samples, len(amplitude) - min_shift_samples + 1))
            sums += np.bincount(bins, weights=np.roll(amplitude, shift), minlength=n_bins)
        means = sums / counts
        total = float(means.sum())
        if not np.isfinite(total) or total <= 0:
            return None, "invalid_surrogate_envelope"
        probs = means / total
        nz = probs > 0
        mi = max(0.0, float(np.sum(probs[nz] * np.log(probs[nz] * n_bins)) / math.log(n_bins)))
        # Only a floating-point tie allowance, never a decimal display precision.
        if mi >= mi_obs - 1e-12:
            exceedances += 1
    return (1 + exceedances) / (n_surrogates + 1), "ok"
