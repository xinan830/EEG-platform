"""Reference 2s/50% Welch and inclusive-bin integration, without platform filtering."""

from dataclasses import dataclass

import numpy as np
from scipy.signal import welch

from app.scientific.electrodes.signals import ElectrodeSignalWindow


ROLES = ("Fz", "Pz", "Oz")
EPSILON = 1e-20


@dataclass(frozen=True)
class MetricSpectra:
    frequencies: np.ndarray
    by_role: dict[str, np.ndarray]
    reasons: dict[str, str]


def short_spectra(source: ElectrodeSignalWindow, *, amplitude_gate: bool) -> MetricSpectra:
    """4s input, V²/Hz outputs; reference amplitude gate belongs only to BrainBeat."""
    count = round(2 * source.sfreq_hz)
    if source.sfreq_hz <= 100 or source.end_sample - source.start_sample != round(4 * source.sfreq_hz):
        raise ValueError("INDIVIDUALIZED_SIGNAL_INVALID: exact 4s input and sampling rate >100 Hz required")
    spectra, reasons = {}, {}
    frequency = np.fft.rfftfreq(count, 1. / source.sfreq_hz)
    mask = (frequency >= 1) & (frequency <= 30)
    for role in ROLES:
        quality = source.quality_sources(role)
        if not np.isfinite(quality).all():
            reasons[role] = "non_finite"
        elif amplitude_gate and np.any(np.abs(quality) > 150e-6):
            reasons[role] = "amplitude_threshold"
        else:
            _, psd = welch(source.role_signal(role), fs=source.sfreq_hz, window="hann", nperseg=count,
                           noverlap=count // 2, detrend="constant", scaling="density")
            if not np.isfinite(psd).all() or np.any(psd < 0):
                reasons[role] = "invalid_power"
            else:
                spectra[role] = psd[mask]
    return MetricSpectra(frequency[mask], spectra, reasons)


def band_power(frequencies: np.ndarray, psd: np.ndarray, low: float, high: float) -> float | None:
    """Use only actual inclusive FFT bins, matching the reference rather than interpolating edges."""
    mask = (frequencies >= low) & (frequencies <= high)
    if high <= low or np.count_nonzero(mask) < 2 or not np.isfinite(psd[mask]).all():
        return None
    value = float(np.trapezoid(psd[mask], frequencies[mask]))
    return value if np.isfinite(value) and value >= 0 else None


def bands(iapf_hz: float) -> dict[str, list[float]]:
    if not np.isfinite(iapf_hz) or not 7 <= iapf_hz <= 13:
        raise ValueError("INDIVIDUALIZED_IAPF_INVALID")
    return {"theta": [max(4., iapf_hz - 6), iapf_hz - 2], "alpha": [iapf_hz - 2, iapf_hz + 2],
            "narrow_alpha": [iapf_hz - 1, iapf_hz + 1], "beta": [iapf_hz + 2, 30.]}
