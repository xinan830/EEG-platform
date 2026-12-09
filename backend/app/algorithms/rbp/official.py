"""Five-band official RBP scientific contract."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ

RBP_FILTER_LOW_HZ = 1.0
RBP_FILTER_HIGH_HZ = 50.0
RBP_NOTCH_HZ = 50.0

RBP_BANDS = FREQUENCY_BANDS_HZ


def five_band_shares(spectrum: Any) -> tuple[dict[str, float], dict[str, float]]:
    """Integrate one V²/Hz PSD and return µV² powers and unitless shares."""
    frequencies = np.asarray(spectrum.freqs, dtype=float)
    density = np.asarray(spectrum.psd[0], dtype=float)
    values, shares, valid, errors = five_band_shares_batch(frequencies, density[None, :])
    if not valid[0]:
        raise ValueError(errors[0] or "RBP 频谱无效")
    return (
        {name: float(value) for (name, _, _), value in zip(RBP_BANDS, values[0])},
        {name: float(value) for (name, _, _), value in zip(RBP_BANDS, shares[0])},
    )


_DEFAULT_FIVE_BAND_SHARES = five_band_shares


def five_band_shares_batch(
    frequencies: np.ndarray,
    psd_matrix: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str | None]]:
    """Integrate all five bands in one matrix operation across candidate channels."""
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
    errors = ["RBP 频谱未完整覆盖 1–50 Hz" if not is_finite else None for is_finite in row_finite]
    if not np.any(row_finite):
        return powers, shares, valid, errors
    band_weights = np.vstack([
        _band_integration_weights(freq, low, high) for _, low, high in RBP_BANDS
    ])
    sub_powers = np.einsum("rf,bf->rb", matrix[row_finite], band_weights, optimize=False) * 1e12
    totals = sub_powers[:, 0] + sub_powers[:, 1] + sub_powers[:, 2] + sub_powers[:, 3] + sub_powers[:, 4]
    bad = (~np.isfinite(totals)) | (totals <= 0) | np.any(sub_powers < 0, axis=1)
    finite_indices = np.flatnonzero(row_finite)
    valid_rows = finite_indices[~bad]
    powers[valid_rows] = sub_powers[~bad]
    shares[valid_rows] = sub_powers[~bad] / totals[~bad, None]
    valid[valid_rows] = True
    for row_i in finite_indices[bad]:
        errors[int(row_i)] = "RBP 1–50 Hz 五频段总功率无效"
    return powers, shares, valid, errors


def _band_integration_weights(frequencies: np.ndarray, low: float, high: float) -> np.ndarray:
    """Return linear-interpolation trapezoid weights equivalent to band_power."""
    x = frequencies
    points = np.concatenate(([low], x[(x > low) & (x < high)], [high]))
    intervals = np.diff(points)
    point_weights = np.zeros(points.size, dtype=float)
    point_weights[:-1] += intervals * 0.5
    point_weights[1:] += intervals * 0.5

    left = np.searchsorted(x, points, side="right") - 1
    left = np.clip(left, 0, x.size - 2)
    fraction = (points - x[left]) / (x[left + 1] - x[left])
    weights = np.zeros(x.size, dtype=float)
    np.add.at(weights, left, point_weights * (1.0 - fraction))
    np.add.at(weights, left + 1, point_weights * fraction)
    return weights


__all__ = ["RBP_BANDS", "RBP_FILTER_LOW_HZ", "RBP_FILTER_HIGH_HZ", "RBP_NOTCH_HZ", "five_band_shares", "five_band_shares_batch"]
