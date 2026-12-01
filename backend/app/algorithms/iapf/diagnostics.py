"""Typed IAPF fit diagnostics carried beside the scalar result."""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.algorithm_runtime.contracts import AlgorithmResult, AlgorithmSeriesResult


class IapfGaussianPeak(BaseModel):
    model_config = ConfigDict(extra="forbid")

    center_hz: float = Field(allow_inf_nan=False)
    height_log10: float = Field(allow_inf_nan=False)
    sigma_hz: float = Field(gt=0, allow_inf_nan=False)


class IapfFitMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_id: Literal["iapf-fit-v1"] = "iapf-fit-v1"
    channel: str = Field(min_length=1)
    requested_range: dict[str, float]
    actual_range: dict[str, float] | None = None
    model_identity: str = Field(min_length=1)
    fit_status: Literal["available", "rejected", "failed", "input_rejected"]
    fit_reason: str | None = None
    fit_range_hz: tuple[float, float] = (3.0, 30.0)
    alpha_search_hz: tuple[float, float] = (7.0, 13.0)
    observed_range_hz: tuple[float, float] = (1.0, 30.0)
    model_settings: dict[str, Any] = Field(default_factory=dict)
    specparam_version: str | None = None
    numpy_version: str | None = None
    scipy_version: str | None = None
    observed_available: bool
    psd_floor_v2_per_hz: float | None = None
    floor_bin_count: int = Field(default=0, ge=0)
    aperiodic_offset_log10: float | None = None
    aperiodic_exponent: float | None = None
    model_r2: float | None = None
    model_mae_log10: float | None = None
    adopted_value_hz: float | None = None
    adopted_source: Literal["peak", "cog"] | None = None
    peak_hz: float | None = None
    peak_height_log10: float | None = None
    peak_sigma_hz: float | None = None
    candidate_peaks: list[IapfGaussianPeak] = Field(default_factory=list)
    cog_hz: float | None = None
    cog_minus_peak_hz: float | None = None
    alpha_residual_ratio: float | None = None
    peak_quality: Literal["good", "weak", "unavailable"] = "unavailable"
    roi_mode: str = "single_channel"
    roi_channels: list[str] = Field(default_factory=list)
    source_channels: list[str] = Field(default_factory=list)
    virtual_oz_sources: list[str] | None = None
    roi_label: str | None = None

    @model_validator(mode="after")
    def validate_finite_metadata(self) -> "IapfFitMetadata":
        numeric = (
            self.psd_floor_v2_per_hz, self.aperiodic_offset_log10,
            self.aperiodic_exponent, self.model_r2, self.model_mae_log10,
            self.adopted_value_hz, self.peak_hz, self.peak_height_log10,
            self.peak_sigma_hz, self.cog_hz, self.cog_minus_peak_hz,
            self.alpha_residual_ratio,
        )
        if any(value is not None and not np.isfinite(value) for value in numeric):
            raise ValueError("IAPF diagnostic metadata must not contain NaN or infinity")
        for interval in (self.fit_range_hz, self.alpha_search_hz, self.observed_range_hz):
            if not all(np.isfinite(value) for value in interval) or interval[1] <= interval[0]:
                raise ValueError("IAPF diagnostic frequency ranges must be finite and increasing")
        for interval in (self.requested_range, self.actual_range):
            if interval is not None and (set(interval) != {"start_s", "end_s"}
                    or not all(np.isfinite(value) for value in interval.values())
                    or interval["start_s"] < 0 or interval["end_s"] <= interval["start_s"]):
                raise ValueError("IAPF diagnostic time ranges must be finite absolute seconds")
        return self


class IapfFitArtifact(BaseModel):
    """Frequency axes and numeric curves are persisted outside JSON summaries."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    metadata: IapfFitMetadata
    axes: dict[str, np.ndarray] = Field(default_factory=dict)
    axis_units: dict[str, str] = Field(default_factory=dict)
    arrays: dict[str, np.ndarray] = Field(default_factory=dict)
    array_units: dict[str, str] = Field(default_factory=dict)

    def window_payload(self) -> dict[str, object]:
        """One on-demand window may carry its bounded fit; trend JSON never does."""
        if sum(value.size for value in (*self.axes.values(), *self.arrays.values())) > 2048:
            raise ValueError("IAPF diagnostic exceeds the single-window cell budget")
        return {"metadata": self.metadata.model_dump(mode="json"),
                "axes": {name: value.tolist() for name, value in self.axes.items()},
                "axis_units": dict(self.axis_units),
                "arrays": {name: value.tolist() for name, value in self.arrays.items()},
                "array_units": dict(self.array_units)}

    @model_validator(mode="after")
    def validate_curves(self) -> "IapfFitArtifact":
        if set(self.axes) != set(self.axis_units) or set(self.arrays) != set(self.array_units):
            raise ValueError("IAPF diagnostic axes and arrays require explicit units")
        if set(self.axes) - {"observed_frequency_hz", "fit_frequency_hz"}:
            raise ValueError("IAPF diagnostic contains an undeclared frequency axis")
        expected_units = {
            "observed_frequency_hz": "Hz", "fit_frequency_hz": "Hz",
            "psd_v2_per_hz": "V^2/Hz", "observed_log10_psd": "log10(V^2/Hz)",
            "aperiodic_fit_log10": "log10(V^2/Hz)", "model_fit_log10": "log10(V^2/Hz)",
            "flattened_log10_psd": "log10(P/background)",
        }
        if any(name not in expected_units for name in (*self.axes, *self.arrays)):
            raise ValueError("IAPF diagnostic contains an undeclared axis or array")
        if any(self.axis_units[name] != expected_units[name] for name in self.axes):
            raise ValueError("IAPF diagnostic frequency axis unit must be Hz")
        if any(self.array_units[name] != expected_units[name] for name in self.arrays):
            raise ValueError("IAPF diagnostic array unit does not match its schema")
        for name, raw_axis in self.axes.items():
            axis = np.asarray(raw_axis, dtype=float)
            if axis.ndim != 1 or not np.isfinite(axis).all() or np.any(np.diff(axis) <= 0):
                raise ValueError(f"IAPF diagnostic axis {name!r} must be finite and increasing")
        for name, raw_values in self.arrays.items():
            values = np.asarray(raw_values, dtype=float)
            if values.ndim != 1 or np.isinf(values).any():
                raise ValueError(f"IAPF diagnostic array {name!r} must be one-dimensional without infinity")
            axis_name = "observed_frequency_hz" if name in {"psd_v2_per_hz", "observed_log10_psd"} else "fit_frequency_hz"
            if axis_name not in self.axes or len(values) != len(self.axes[axis_name]):
                raise ValueError(f"IAPF diagnostic array {name!r} must match its frequency axis")
            if np.isnan(values).any():
                raise ValueError(f"IAPF diagnostic array {name!r} must not contain NaN")
        fit_names = {"aperiodic_fit_log10", "model_fit_log10", "flattened_log10_psd"}
        has_fit_curves = bool(fit_names & self.arrays.keys())
        if has_fit_curves and not fit_names <= self.arrays.keys():
            raise ValueError("IAPF fitted curves must include background, model and flattened spectra")
        if self.metadata.observed_available and not {"psd_v2_per_hz", "observed_log10_psd"} <= self.arrays.keys():
            raise ValueError("IAPF observed curves require both linear and log10 PSD")
        if has_fit_curves != ("fit_frequency_hz" in self.axes):
            raise ValueError("IAPF fitted curves and fit frequency axis must be present together")
        if self.metadata.observed_available != ("observed_frequency_hz" in self.axes):
            raise ValueError("IAPF observed availability must match observed curve presence")
        return self


class IapfAlgorithmResult(AlgorithmResult):
    fit_diagnostics: IapfFitArtifact | None = None


class IapfAlgorithmSeriesResult(AlgorithmSeriesResult):
    fit_diagnostics: list[IapfFitArtifact | None] = Field(default_factory=list)
