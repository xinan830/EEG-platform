"""Reference metric formulas; mutable history belongs to an explicit analysis state."""

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.special import expit

from app.scientific.individualized_state import IndividualizedMetricState, LogEmaState, StabilityState
from app.scientific.primitives.aperiodic import fit_aperiodic
from .spectrum import EPSILON, ROLES, MetricSpectra, band_power, bands


@dataclass(frozen=True)
class MetricFrame:
    values: dict[str, float | None]
    states: dict[str, str]
    diagnostics: dict[str, Any]


def fatigue(spectra: MetricSpectra, state: IndividualizedMetricState, iapf_hz: float) -> MetricFrame:
    limits = bands(iapf_hz)
    values, states, raw = {}, {}, {}
    for role in ROLES:
        psd = spectra.by_role.get(role)
        theta = band_power(spectra.frequencies, psd, *limits["theta"]) if psd is not None else None
        beta = band_power(spectra.frequencies, psd, *limits["beta"]) if psd is not None else None
        logged = float(np.log(theta + EPSILON) - np.log(beta + EPSILON)) if (
            theta is not None and beta is not None and theta > 0 and beta > 0) else None
        raw[role] = {"theta_v2": theta, "beta_v2": beta, "log_ratio": logged}
        values[role], states[role] = state.ema.setdefault(role, LogEmaState()).update_log(logged)
        if role in spectra.reasons:
            states[role] = spectra.reasons[role]
    return MetricFrame(values, states, {"powers": raw, "bands_hz": limits})


def _brainbeat_log(frequencies, fz, pz, limits):
    totals = [band_power(frequencies, psd, 1, 30) for psd in (fz, pz)]
    if any(value is None or value <= 0 for value in totals):
        return None
    theta, alpha = band_power(frequencies, fz, *limits["theta"]), band_power(frequencies, pz, *limits["alpha"])
    if theta is None or alpha is None or theta <= 0 or alpha <= 0:
        return None
    theta_rel, alpha_rel = theta / (totals[0] + EPSILON), alpha / (totals[1] + EPSILON)
    return float(np.log(theta_rel + EPSILON) - np.log(alpha_rel + EPSILON))


def brainbeat(spectra: MetricSpectra, state: IndividualizedMetricState, iapf_hz: float) -> MetricFrame:
    limits = bands(iapf_hz)
    raw, flat, fits = None, None, {}
    if all(role in spectra.by_role for role in ("Fz", "Pz")):
        fz, pz = spectra.by_role["Fz"], spectra.by_role["Pz"]
        raw = _brainbeat_log(spectra.frequencies, fz, pz, limits)
        residuals = {}
        for role in ("Fz", "Pz"):
            psd = spectra.by_role[role]
            fit = fit_aperiodic(spectra.frequencies, psd)
            fits[role] = vars(fit)
            if fit.reason is None:
                with np.errstate(over="ignore", invalid="ignore"):
                    background = 10. ** (fit.offset - fit.exponent * np.log10(spectra.frequencies))
                if np.isfinite(background).all():
                    residuals[role] = np.clip(psd - background, 0, None)
        if len(residuals) == 2:
            flat = _brainbeat_log(spectra.frequencies, residuals["Fz"], residuals["Pz"], limits)
    values, states = {}, {}
    for name, logged in (("brainbeat", raw), ("brainbeat_flat", flat)):
        values[name], states[name] = state.ema.setdefault(name, LogEmaState()).update_log(logged)
    return MetricFrame(values, states, {"bands_hz": limits, "fits": fits,
                                      "current_window_fits": True, "log_raw": raw, "log_flat": flat})


def meditation(spectra: MetricSpectra, state: IndividualizedMetricState, iapf_hz: float) -> MetricFrame:
    limits = bands(iapf_hz)
    wide, narrow, ready, stability = {}, {}, {}, {}
    for role in ROLES:
        psd = spectra.by_role.get(role)
        total = band_power(spectra.frequencies, psd, 1, 30) if psd is not None else None
        for target, band in ((wide, "alpha"), (narrow, "narrow_alpha")):
            power = band_power(spectra.frequencies, psd, *limits[band]) if total is not None and total > 0 else None
            target[role] = power / total if power is not None else None
        stability[role], ready[role] = state.stability.setdefault(role, StabilityState()).update(narrow[role])
    posterior = [role for role in ("Pz", "Oz") if wide[role] is not None and narrow[role] is not None]
    posterior_wide, posterior_narrow = None, None
    if posterior:
        pooled = np.mean([spectra.by_role[role] for role in posterior], axis=0)
        total = band_power(spectra.frequencies, pooled, 1, 30)
        if total is not None and total > 0:
            posterior_wide = band_power(spectra.frequencies, pooled, *limits["alpha"]) / total
            posterior_narrow = band_power(spectra.frequencies, pooled, *limits["narrow_alpha"]) / total
    relaxation = float(100 * expit((posterior_narrow - .15) / .055)) if posterior_narrow is not None else None
    sd_valid = posterior_wide is not None and posterior_wide >= .02 and wide["Fz"] is not None
    spatial = float(100 * expit((wide["Fz"] / posterior_wide - .45) / .15)) if sd_valid else None
    weights = {"Fz": .2, "Pz": .4, "Oz": .4}
    current = [role for role in ROLES if narrow[role] is not None]
    stability_ready = bool(current) and all(ready[role] for role in current)
    usable = current if stability_ready else []
    stable = None
    if usable:
        normalized = sum(weights[role] * stability[role] for role in usable) / sum(weights[role] for role in usable)
        stable = float(np.clip((normalized - .40) / .50 * 100, 0, 100))
    blend = {"stability": .8 if stable is not None and spatial is not None else float(stable is not None),
             "spatial_distribution": .2 if stable is not None and spatial is not None else float(spatial is not None)}
    composite = (blend["stability"] * (stable or 0) + blend["spatial_distribution"] * (spatial or 0)
                 if stable is not None or spatial is not None else None)
    values = {"relaxation": relaxation, "spatial_distribution": spatial, "rhythm_stability": stable,
              "composite_meditation": composite}
    states = {name: "ready" if value is not None else "warmup" if name == "rhythm_stability" else "unavailable"
              for name, value in values.items()}
    return MetricFrame(values, states, {"sd_valid": sd_valid, "stability_ready": stability_ready,
                                      "ready_by_role": ready, "history_sizes":
                                          {role: len(state.stability[role].values) for role in ROLES},
                                      "component_weights": blend, "stability_role_weights":
                                          {role: weights[role] / sum(weights[r] for r in usable) for role in usable},
                                      "warmup_neutral_diagnostic": 50., "bands_hz": limits})
