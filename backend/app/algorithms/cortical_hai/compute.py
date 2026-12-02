"""Cortical/HAI formula owner; consumes prepared signals and never filters."""

from dataclasses import dataclass
from typing import Any

import numpy as np

from app.scientific.electrodes.signals import ElectrodeSignalWindow
from app.scientific.primitives.aperiodic import fit_aperiodic
from .spectrum import clean_time_spectrum, role_clean_mask


ROLES = ("Fz", "Pz", "Oz")
FIT_ROLES = (*ROLES, "Pz+Oz")
ARRAY_UNITS = {
    "aperiodic_exponent": "dimensionless", "aperiodic_offset": "log10(V^2/Hz)",
    "hai": "log10_ratio", "clean_ratio": "ratio", "fit_r_squared": "ratio",
    "fit_error": "log10(V^2/Hz)",
}


@dataclass(frozen=True)
class CorticalHaiFrame:
    arrays: dict[str, np.ndarray]
    quality: str
    failures: dict[str, dict[str, Any]]
    evidence: dict[str, Any]


def raw_hai(frequencies: np.ndarray, psd: np.ndarray) -> float | None:
    """log10(P[13,25]/P[1,8]), inclusive bins, no edge interpolation or 1/f subtraction."""
    powers = []
    for low, high in ((13, 25), (1, 8)):
        selected = (frequencies >= low) & (frequencies <= high)
        if selected.sum() < 2 or not np.isfinite(psd[selected]).all():
            return None
        powers.append(float(np.trapezoid(psd[selected], frequencies[selected])))
    if min(powers) <= 0 or not np.isfinite(powers).all():
        return None
    value = float(np.log10(powers[0] / powers[1]))
    return value if np.isfinite(value) else None


def compute_cortical_hai(source: ElectrodeSignalWindow) -> CorticalHaiFrame:
    """Independent Fz/Pz/Oz outputs plus posterior fit on common clean support."""
    if source.sfreq_hz <= 100 or not set(ROLES) <= set(source.plan.roles):
        raise ValueError("CORTICAL_HAI_INPUT_INVALID: Fz/Pz/Oz and sampling rate >100 Hz required")
    arrays = {name: np.full(3 if name == "hai" else 4, np.nan) for name in ARRAY_UNITS}
    masks = {role: role_clean_mask(source, role) for role in ROLES}
    failures, qualities = {}, {}
    for index, role in enumerate(FIT_ROLES):
        pooled = role == "Pz+Oz"
        clean = masks["Pz"] & masks["Oz"] if pooled else masks[role]
        values = (np.column_stack((source.role_signal("Pz"), source.role_signal("Oz"))) if pooled
                  else source.role_signal(role)[:, None])
        frequencies, spectra, quality = clean_time_spectrum(values, clean, source.sfreq_hz)
        qualities[role] = quality
        arrays["clean_ratio"][index] = quality["clean_ratio"]
        if quality["reason"]:
            failures[role] = {"spectrum": quality["reason"]}
            continue
        psd = spectra.mean(axis=0)
        if np.isfinite(psd).all() and np.any(psd > 0):
            psd = np.maximum(psd, 1e-20)
        if not pooled:
            hai = raw_hai(frequencies, psd)
            if hai is None:
                failures.setdefault(role, {})["hai"] = "invalid_band_power"
            else:
                arrays["hai"][index] = hai
        fit = fit_aperiodic(frequencies, psd)
        if fit.reason:
            failures.setdefault(role, {})["aperiodic"] = fit.reason
        else:
            arrays["aperiodic_exponent"][index] = fit.exponent
            arrays["aperiodic_offset"][index] = fit.offset
            arrays["fit_r_squared"][index] = fit.r_squared
            arrays["fit_error"][index] = fit.mean_absolute_error
    has_value = any(np.isfinite(arrays[name]).any() for name in ("hai", "aperiodic_exponent"))
    pipeline = {**source.evidence, "algorithm_spectrum": {
        "read_range_hz": [1., 30.], "fit_range_hz": [3., 30.],
        "integration_bands_hz": [[13., 25.], [1., 8.]],
        "welch_segment_s": 4., "welch_overlap": .5,
        "integration": "inclusive_bins_trapezoid", "span_weighting": "covered_samples",
        "psd_floor_v2_hz": 1e-20,
    }}
    return CorticalHaiFrame(
        arrays, "clean" if not failures else "partial" if has_value else "gate_failed", failures,
        {"source_quality": qualities, "extensions": {
            "scientific_pipeline": pipeline,
            "cortical_hai": {"roles": list(ROLES), "fit_roles": list(FIT_ROLES), "failures": failures},
        }, "calculation_trace": {"hai": "log10(P[13,25]/P[1,8])", "smoothing": "none"}},
    )
