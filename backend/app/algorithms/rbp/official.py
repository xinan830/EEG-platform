"""Five-band official RBP scientific contract."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.scientific.primitives.spectral import band_power
from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ

RBP_FILTER_LOW_HZ = 1.0
RBP_FILTER_HIGH_HZ = 50.0
RBP_NOTCH_HZ = 50.0

RBP_BANDS = FREQUENCY_BANDS_HZ


def five_band_shares(spectrum: Any) -> tuple[dict[str, float], dict[str, float]]:
    """Integrate one V²/Hz PSD and return µV² powers and unitless shares."""
    frequencies = np.asarray(spectrum.freqs, dtype=float)
    density = np.asarray(spectrum.psd[0], dtype=float)
    if (len(frequencies) < 2 or frequencies[0] > RBP_FILTER_LOW_HZ
            or frequencies[-1] < RBP_FILTER_HIGH_HZ or not np.isfinite(density).all()):
        raise ValueError("RBP 频谱未完整覆盖 1–50 Hz")
    powers = {
        name: float(band_power(frequencies, density, low, high) * 1e12)
        for name, low, high in RBP_BANDS
    }
    total = sum(powers.values())
    if not np.isfinite(total) or total <= 0 or any(value < 0 for value in powers.values()):
        raise ValueError("RBP 1–50 Hz 五频段总功率无效")
    return powers, {name: value / total for name, value in powers.items()}


_DEFAULT_FIVE_BAND_SHARES = five_band_shares


def five_band_shares_batch(
    frequencies: np.ndarray,
    psd_matrix: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str | None]]:
    """Vectorized five-band integration across all candidate channels (C, F)."""
    freq = np.asarray(frequencies, dtype=float)
    matrix = np.asarray(psd_matrix, dtype=float)
    n_rows = matrix.shape[0]
    n_bands = len(RBP_BANDS)
    powers = np.full((n_rows, n_bands), np.nan, dtype=float)
    shares = np.full((n_rows, n_bands), np.nan, dtype=float)
    valid = np.zeros(n_rows, dtype=bool)
    errors: list[str | None] = [None] * n_rows
    if len(freq) < 2 or freq[0] > RBP_FILTER_LOW_HZ or freq[-1] < RBP_FILTER_HIGH_HZ:
        return powers, shares, valid, ["RBP 频谱未完整覆盖 1–50 Hz"] * n_rows
    row_finite = np.isfinite(matrix).all(axis=1)
    for idx in range(n_rows):
        if not row_finite[idx]:
            errors[idx] = "RBP 频谱未完整覆盖 1–50 Hz"
    if not np.any(row_finite):
        return powers, shares, valid, errors
    sub_powers = np.column_stack([
        np.asarray(band_power(freq, matrix[row_finite], low, high), dtype=float) * 1e12
        for _, low, high in RBP_BANDS
    ])
    totals = np.sum(sub_powers, axis=1)
    bad = (~np.isfinite(totals)) | (totals <= 0) | np.any(sub_powers < 0, axis=1)
    finite_indices = np.flatnonzero(row_finite)
    for local_i, row_i in enumerate(finite_indices):
        if bad[local_i]:
            errors[int(row_i)] = "RBP 1–50 Hz 五频段总功率无效"
        else:
            powers[row_i] = sub_powers[local_i]
            shares[row_i] = sub_powers[local_i] / totals[local_i]
            valid[row_i] = True
    return powers, shares, valid, errors


__all__ = ["RBP_BANDS", "RBP_FILTER_LOW_HZ", "RBP_FILTER_HIGH_HZ", "RBP_NOTCH_HZ", "five_band_shares", "five_band_shares_batch"]
