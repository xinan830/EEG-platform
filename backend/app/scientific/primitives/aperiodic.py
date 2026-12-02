"""Fixed 3–30 Hz specparam fit for standalone modules; no IAPF peak gate."""

from dataclasses import dataclass
import logging

import numpy as np
from specparam import SpectralModel


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AperiodicFit:
    offset: float | None = None
    exponent: float | None = None
    r_squared: float | None = None
    mean_absolute_error: float | None = None
    reason: str | None = None


def fit_aperiodic(frequencies_hz: np.ndarray, psd_v2_hz: np.ndarray) -> AperiodicFit:
    """Fit positive exponent and log10(V²/Hz) offset from a linear density PSD."""
    frequencies = np.asarray(frequencies_hz, dtype=np.float64)
    psd = np.asarray(psd_v2_hz, dtype=np.float64)
    if (frequencies.ndim != 1 or psd.shape != frequencies.shape or not np.isfinite(frequencies).all()
            or len(frequencies) < 4 or np.any(np.diff(frequencies) <= 0)):
        raise ValueError("APERIODIC_INPUT_INVALID: expected increasing frequencies and one density spectrum")
    mask = (frequencies >= 3) & (frequencies <= 30)
    grid, density = frequencies[mask], psd[mask]
    if (len(grid) < 4 or grid[0] > 3 + 1e-10 or grid[-1] < 30 - 1e-10
            or not np.isfinite(density).all() or np.any(density < 0) or not np.any(density > 0)):
        return AperiodicFit(reason="invalid_fit_spectrum")
    model = SpectralModel(
        aperiodic_mode="fixed", periodic_mode="gaussian", peak_width_limits=[1., 8.],
        max_n_peaks=4, peak_threshold=1.5, verbose=False,
    )
    try:
        model.fit(grid, np.maximum(density, 1e-20))
        offset, exponent = np.asarray(model.results.get_params("aperiodic", version="fit"), dtype=float)
        r_squared = float(model.get_metrics("gof", "rsquared"))
        error = float(model.get_metrics("error", "mae"))
        if not np.isfinite([offset, exponent, r_squared, error]).all():
            return AperiodicFit(reason="non_finite_fit")
        return AperiodicFit(float(offset), float(exponent), r_squared, error)
    except Exception:
        logger.exception("Standalone aperiodic fit failed on 3–30 Hz (%d bins)", len(grid))
        return AperiodicFit(reason="specparam_fit_failed")
