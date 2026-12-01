"""Official IAPF calculation using the current specparam fit contract."""

from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
import logging

import numpy as np
try:
    import specparam
    from specparam import SpectralModel
except ImportError:
    specparam = None
    SpectralModel = None

from app.algorithms.iapf.diagnostics import IapfFitArtifact, IapfFitMetadata, IapfGaussianPeak
from app.scientific.primitives.spectral import SpectralEstimate

FIT_RANGE_HZ = (3.0, 30.0)
ALPHA_RANGE_HZ = (7.0, 13.0)
OBSERVED_RANGE_HZ = (1.0, 30.0)
PSD_FLOOR_V2_PER_HZ = 1e-20
MODEL_SETTINGS = {
    "aperiodic_mode": "fixed",
    "periodic_mode": "gaussian",
    "peak_width_limits_hz": [1.0, 8.0],
    "max_n_peaks": 4,
    "peak_threshold": 1.5,
}
MINIMUM_R2 = 0.80
MAXIMUM_MAE_LOG10 = 0.20
MINIMUM_PEAK_HEIGHT_LOG10 = 0.20
MINIMUM_COG_ALPHA_LOG10_EXCESS = 0.05
MINIMUM_COG_RELATIVE_EXCESS = 0.02
DIAGNOSTIC_PEAK_HEIGHT_LOG10 = 0.10
MAXIMUM_PEAK_COG_DIFFERENCE_HZ = 1.0
logger = logging.getLogger(__name__)


def model_evidence() -> dict[str, object]:
    """Model/dependency identity shared by IAPF and its individualized consumers."""
    return {"model": "specparam-fixed-gaussian", "settings": deepcopy(MODEL_SETTINGS),
            "scientific_version": "official-iapf-v7-specparam",
            "implementation_identity": "iapf-runtime-v12-specparam-posterior-roi",
            "specparam_version": getattr(specparam, "__version__", None),
            "fit_range_hz": list(FIT_RANGE_HZ), "alpha_search_hz": list(ALPHA_RANGE_HZ),
            "minimum_r2": MINIMUM_R2, "maximum_mae_log10": MAXIMUM_MAE_LOG10,
            "minimum_peak_height_log10": MINIMUM_PEAK_HEIGHT_LOG10,
            "minimum_cog_alpha_log10_excess": MINIMUM_COG_ALPHA_LOG10_EXCESS,
            "minimum_cog_relative_excess": MINIMUM_COG_RELATIVE_EXCESS}


@dataclass(frozen=True)
class IAPFEstimate:
    value: float | None
    source: str | None
    gate_failed: str | None
    model_r2: float | None
    model_error: float | None
    peak_hz: float | None
    cog: float | None
    peak_height_log10: float | None = None
    peak_sigma_hz: float | None = None
    alpha_residual_ratio: float | None = None
    alpha_relative_excess: float | None = None
    max_alpha_log10_excess: float | None = None
    peak_quality: str = "unavailable"
    fit_diagnostics: IapfFitArtifact | None = None
    roi_info: dict[str, object] | None = None

    def evidence(self) -> dict[str, object]:
        payload = {"source": self.source, "peak_hz": self.peak_hz, "cog_hz": self.cog,
                   "peak_height_log10": self.peak_height_log10, "peak_sigma_hz": self.peak_sigma_hz,
                   "model_r2": self.model_r2, "model_mae_log10": self.model_error,
                   "alpha_residual_ratio": self.alpha_residual_ratio,
                   "alpha_relative_excess": self.alpha_relative_excess,
                   "max_alpha_log10_excess": self.max_alpha_log10_excess,
                   "peak_quality": self.peak_quality, "fit_reason": self.gate_failed,
                   "model": model_evidence()}
        if self.roi_info:
            payload["posterior_roi"] = dict(self.roi_info)
        return payload


def _finite_scalar(value: object) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if np.isfinite(result) else None


def _roi_metadata_fields(roi_info: dict[str, object] | None) -> dict[str, object]:
    if not roi_info:
        return {}
    return {
        "roi_mode": str(roi_info.get("roi_mode") or "single_channel"),
        "roi_channels": [str(item) for item in (roi_info.get("roi_channels") or ())],
        "source_channels": [str(item) for item in (roi_info.get("source_channels") or ())],
        "virtual_oz_sources": ([str(item) for item in roi_info["virtual_oz_sources"]]
                               if roi_info.get("virtual_oz_sources") else None),
        "roi_label": str(roi_info["roi_label"]) if roi_info.get("roi_label") is not None else None,
    }


def _failure(reason: str, *, observed: tuple[np.ndarray, np.ndarray] | None = None,
             channel: str, requested_range: dict[str, float] | None,
             actual_range: dict[str, float] | None, floor_count: int = 0,
             roi_info: dict[str, object] | None = None) -> IAPFEstimate:
    diagnostic = None
    if observed is not None and requested_range is not None:
        freqs, psd = observed
        metadata = IapfFitMetadata(
            channel=channel, requested_range=requested_range, actual_range=actual_range,
            model_identity=f"specparam-{getattr(specparam, '__version__', 'unavailable')}", fit_status="failed",
            fit_reason=reason, observed_available=True,
            psd_floor_v2_per_hz=PSD_FLOOR_V2_PER_HZ, floor_bin_count=floor_count,
            model_settings=MODEL_SETTINGS, specparam_version=getattr(specparam, "__version__", None),
            numpy_version=np.__version__, scipy_version=_scipy_version(),
            **_roi_metadata_fields(roi_info),
        )
        diagnostic = IapfFitArtifact(
            metadata=metadata,
            axes={"observed_frequency_hz": freqs},
            axis_units={"observed_frequency_hz": "Hz"},
            arrays={"psd_v2_per_hz": psd,
                    "observed_log10_psd": np.log10(np.maximum(psd, PSD_FLOOR_V2_PER_HZ))},
            array_units={"psd_v2_per_hz": "V^2/Hz",
                         "observed_log10_psd": "log10(V^2/Hz)"},
        )
    return IAPFEstimate(None, None, reason, None, None, None, None,
                        fit_diagnostics=diagnostic, roi_info=roi_info)


def _scipy_version() -> str:
    import scipy

    return scipy.__version__


def estimate_iapf(
    spectrum: SpectralEstimate,
    *,
    channel: str = "unknown",
    requested_range: dict[str, float] | None = None,
    actual_range: dict[str, float] | None = None,
    include_diagnostics: bool = False,
    roi_info: dict[str, object] | None = None,
) -> IAPFEstimate:
    """Fit one averaged linear PSD once; optionally retain its display curves."""
    if not include_diagnostics:
        requested_range = None
    if spectrum.gate_failed or not len(spectrum.freqs):
        return _failure(spectrum.gate_failed or "low_quality", channel=channel,
                        requested_range=requested_range, actual_range=actual_range,
                        roi_info=roi_info)

    freqs = np.asarray(spectrum.freqs, dtype=np.float64)
    raw_psd = np.asarray(spectrum.psd, dtype=np.float64)
    if (freqs.ndim != 1 or raw_psd.ndim != 2 or raw_psd.shape[-1] != len(freqs)
            or raw_psd.shape[0] < 1 or not np.isfinite(freqs).all()
            or np.any(np.diff(freqs) <= 0)):
        return _failure("invalid_spectral_shape", channel=channel,
                        requested_range=requested_range, actual_range=actual_range,
                        roi_info=roi_info)

    observed_mask = (freqs >= OBSERVED_RANGE_HZ[0]) & (freqs <= OBSERVED_RANGE_HZ[1])
    observed_freqs = freqs[observed_mask]
    observed_raw = raw_psd.mean(axis=0)[observed_mask]
    if (len(observed_freqs) < 4 or not np.isfinite(observed_raw).all()
            or np.any(observed_raw < 0) or np.all(observed_raw == 0)):
        return _failure("invalid_observed_psd", channel=channel,
                        requested_range=requested_range, actual_range=actual_range,
                        roi_info=roi_info)
    steps = np.diff(observed_freqs)
    if not len(steps) or not np.allclose(steps, steps[0], rtol=1e-5, atol=1e-10):
        return _failure("invalid_frequency_spacing", observed=(observed_freqs, observed_raw),
                        channel=channel, requested_range=requested_range,
                        actual_range=actual_range, roi_info=roi_info)

    floor_count = int(np.count_nonzero(observed_raw < PSD_FLOOR_V2_PER_HZ))
    observed_psd = np.maximum(observed_raw, PSD_FLOOR_V2_PER_HZ)
    fit_mask = (observed_freqs >= FIT_RANGE_HZ[0]) & (observed_freqs <= FIT_RANGE_HZ[1])
    fit_freqs, fit_psd = observed_freqs[fit_mask], observed_psd[fit_mask]
    if (len(fit_freqs) < 4 or fit_freqs[0] > FIT_RANGE_HZ[0] + 1e-10
            or fit_freqs[-1] < FIT_RANGE_HZ[1] - 1e-10):
        return _failure("insufficient_fit_bins", observed=(observed_freqs, observed_psd),
                        channel=channel, requested_range=requested_range,
                        actual_range=actual_range, floor_count=floor_count, roi_info=roi_info)

    if SpectralModel is None:
        return _failure("specparam_dependency_unavailable", observed=(observed_freqs, observed_psd),
                        channel=channel, requested_range=requested_range,
                        actual_range=actual_range, floor_count=floor_count, roi_info=roi_info)
    try:
        model = SpectralModel(
            aperiodic_mode=MODEL_SETTINGS["aperiodic_mode"],
            periodic_mode=MODEL_SETTINGS["periodic_mode"],
            peak_width_limits=MODEL_SETTINGS["peak_width_limits_hz"],
            max_n_peaks=MODEL_SETTINGS["max_n_peaks"],
            peak_threshold=MODEL_SETTINGS["peak_threshold"],
            verbose=False,
        )
        model.fit(fit_freqs, fit_psd)
        params = model.results.get_params("periodic", version="fit")
        peaks = np.asarray(params, dtype=np.float64)
        peaks = peaks.reshape((-1, 3)) if peaks.size else np.empty((0, 3), dtype=np.float64)
        offset, exponent = np.asarray(model.results.get_params("aperiodic", version="fit"), dtype=np.float64)
        model_log = np.asarray(model.results.model.get_component("full", space="log"), dtype=np.float64)
        aperiodic_log = np.asarray(model.results.model.get_component("aperiodic", space="log"), dtype=np.float64)
        r2 = _finite_scalar(model.get_metrics("gof", "rsquared"))
        mae = _finite_scalar(model.get_metrics("error", "mae"))
        offset, exponent = _finite_scalar(offset), _finite_scalar(exponent)
        if (model_log.shape != fit_freqs.shape or aperiodic_log.shape != fit_freqs.shape
                or not np.isfinite(model_log).all() or not np.isfinite(aperiodic_log).all()
                or not np.isfinite(peaks).all() or r2 is None or mae is None
                or offset is None or exponent is None):
            raise ValueError("specparam returned non-finite or mismatched model output")
    except Exception as exc:
        logger.exception("IAPF specparam fit failed: channel=%s range=%s", channel, actual_range)
        reason = ("specparam_interface_unsupported" if isinstance(exc, (AttributeError, TypeError))
                  else "specparam_fit_failed")
        return _failure(reason, observed=(observed_freqs, observed_psd),
                        channel=channel, requested_range=requested_range,
                        actual_range=actual_range, floor_count=floor_count, roi_info=roi_info)

    alpha_mask = (fit_freqs >= ALPHA_RANGE_HZ[0]) & (fit_freqs <= ALPHA_RANGE_HZ[1])
    alpha_freqs = fit_freqs[alpha_mask]
    alpha_psd = fit_psd[alpha_mask]
    alpha_background = np.power(10.0, aperiodic_log[alpha_mask])
    positive_residual = np.maximum(alpha_psd - alpha_background, 0.0)
    residual_sum = float(positive_residual.sum())
    background_sum = float(alpha_background.sum())
    alpha_relative_excess = (
        residual_sum / background_sum
        if np.isfinite(residual_sum) and np.isfinite(background_sum) and background_sum > 0
        else 0.0
    )
    alpha_log_excess = np.log10(alpha_psd) - aperiodic_log[alpha_mask]
    max_alpha_log_excess = float(np.max(alpha_log_excess)) if alpha_log_excess.size else 0.0
    cog = (
        float(np.sum(alpha_freqs * positive_residual) / residual_sum)
        if (np.isfinite(residual_sum) and residual_sum > 0
            and max_alpha_log_excess >= MINIMUM_COG_ALPHA_LOG10_EXCESS
            and alpha_relative_excess >= MINIMUM_COG_RELATIVE_EXCESS)
        else None
    )
    total_residual = float(np.maximum(fit_psd - np.power(10.0, aperiodic_log), 0.0).sum())
    residual_ratio = (residual_sum / total_residual
                      if total_residual > 0 and np.isfinite(total_residual) else None)

    alpha_peaks = [row for row in peaks if ALPHA_RANGE_HZ[0] <= row[0] <= ALPHA_RANGE_HZ[1]]
    alpha_peaks.sort(key=lambda row: (-float(row[1]), float(row[0])))
    candidate = alpha_peaks[0] if alpha_peaks else None
    peak_hz, height, sigma = (map(float, candidate) if candidate is not None else (None, None, None))
    difference = abs(peak_hz - cog) if peak_hz is not None and cog is not None else None
    peak_quality = ("good" if height is not None and height >= DIAGNOSTIC_PEAK_HEIGHT_LOG10
                    and difference is not None and difference <= MAXIMUM_PEAK_COG_DIFFERENCE_HZ
                    else "weak" if candidate is not None else "unavailable")

    reason = None
    if r2 < MINIMUM_R2:
        reason = "model_r2_below_threshold"
    elif mae > MAXIMUM_MAE_LOG10:
        reason = "model_mae_above_threshold"
    value = None
    source = None
    if reason is None:
        if candidate is not None and height >= MINIMUM_PEAK_HEIGHT_LOG10:
            value, source = peak_hz, "peak"
        elif cog is not None:
            value, source = cog, "cog"
        else:
            reason = "no_peak_no_cog"

    diagnostic = None
    if include_diagnostics and requested_range is not None:
        flattened = np.log10(fit_psd) - aperiodic_log
        metadata = IapfFitMetadata(
            channel=channel, requested_range=requested_range, actual_range=actual_range,
            model_identity=f"specparam-{specparam.__version__}",
            fit_status="available" if reason is None else "rejected", fit_reason=reason,
            observed_available=True, psd_floor_v2_per_hz=PSD_FLOOR_V2_PER_HZ,
            floor_bin_count=floor_count, aperiodic_offset_log10=offset,
            aperiodic_exponent=exponent, model_r2=r2, model_mae_log10=mae,
            adopted_value_hz=value, adopted_source=source, peak_hz=peak_hz,
            peak_height_log10=height, peak_sigma_hz=sigma,
            candidate_peaks=[IapfGaussianPeak(center_hz=float(row[0]),
                                              height_log10=float(row[1]),
                                              sigma_hz=float(row[2])) for row in alpha_peaks],
            cog_hz=cog,
            cog_minus_peak_hz=(cog - peak_hz if cog is not None and peak_hz is not None else None),
            alpha_residual_ratio=residual_ratio, peak_quality=peak_quality,
            model_settings=MODEL_SETTINGS, specparam_version=specparam.__version__,
            numpy_version=np.__version__, scipy_version=_scipy_version(),
            **_roi_metadata_fields(roi_info),
        )
        diagnostic = IapfFitArtifact(
            metadata=metadata,
            axes={"observed_frequency_hz": observed_freqs, "fit_frequency_hz": fit_freqs},
            axis_units={"observed_frequency_hz": "Hz", "fit_frequency_hz": "Hz"},
            arrays={"psd_v2_per_hz": observed_psd,
                    "observed_log10_psd": np.log10(observed_psd),
                    "aperiodic_fit_log10": aperiodic_log,
                    "model_fit_log10": model_log,
                    "flattened_log10_psd": flattened},
            array_units={"psd_v2_per_hz": "V^2/Hz",
                         "observed_log10_psd": "log10(V^2/Hz)",
                         "aperiodic_fit_log10": "log10(V^2/Hz)",
                         "model_fit_log10": "log10(V^2/Hz)",
                         "flattened_log10_psd": "log10(P/background)"},
        )

    return IAPFEstimate(
        value=value, source=source, gate_failed=reason, model_r2=r2, model_error=mae,
        peak_hz=peak_hz, cog=cog, peak_height_log10=height, peak_sigma_hz=sigma,
        alpha_residual_ratio=residual_ratio,
        alpha_relative_excess=alpha_relative_excess,
        max_alpha_log10_excess=max_alpha_log_excess,
        peak_quality=peak_quality,
        fit_diagnostics=diagnostic, roi_info=roi_info,
    )
