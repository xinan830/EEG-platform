"""Typed request, response, diagnostics, and provenance contracts for dynamic connectivity states."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest


class DynamicConnectivityStatesRequest(BaseModel):
    start_s: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    end_s: Optional[float] = Field(default=None, gt=0.0, allow_inf_nan=False)
    metric: Literal["wpli", "coherence", "plv"] = "wpli"
    band: Literal["delta", "theta", "alpha", "beta", "gamma"] = "alpha"
    window_s: float = Field(default=10.0, ge=2.0, le=120.0, allow_inf_nan=False)
    step_s: float = Field(default=5.0, gt=0.0, le=120.0, allow_inf_nan=False)
    state_count: int = Field(default=4, ge=2, le=8)
    standardize_edges: bool = False
    random_seed: int = Field(default=42, ge=0, le=2_147_483_647)
    repeat_count: Literal[5] = 5
    montage_id: Optional[str] = None
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)
    low_hz: float = Field(default=1.0, gt=0.0, allow_inf_nan=False)
    high_hz: float = Field(default=50.0, gt=0.0, allow_inf_nan=False)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _validate_bounds(self) -> "DynamicConnectivityStatesRequest":
        for name, val in (
            ("start_s", self.start_s),
            ("end_s", self.end_s),
            ("window_s", self.window_s),
            ("step_s", self.step_s),
            ("low_hz", self.low_hz),
            ("high_hz", self.high_hz),
            ("notch_hz", self.notch_hz),
        ):
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} 必须为有限数值。")
        if self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("end_s 必须大于 start_s。")
        if self.step_s > self.window_s:
            raise ValueError("step_s 不能大于 window_s。")
        if self.high_hz <= self.low_hz:
            raise ValueError("high_hz 必须大于 low_hz。")
        return self


class DynamicConnectivityWindowRowDto(BaseModel):
    grid_index: int
    start_sample: int
    end_sample: int
    start_s: float
    end_s: float
    center_s: float
    available: bool
    unavailable_reason: str | None = None
    state_id: int | None = None
    state_label: str | None = None
    mean_strength: float | None = None
    clean_epoch_count: int | None = None
    epoch_count: int | None = None


class DynamicConnectivityStateSummaryDto(BaseModel):
    state_id: int
    state_label: str
    window_count: int
    occupancy: float
    run_count: int
    occurrence_per_valid_min: float
    mean_duration_s: float
    mean_strength: float
    max_strength: float
    mean_matrix: list[list[float]]


class DynamicConnectivityTransitionRowDto(BaseModel):
    from_state_id: int
    from_state_label: str
    outgoing_count: int
    probabilities: list[float] | None = None
    unavailable_reason: str | None = None


class DynamicConnectivitySilhouetteCandidateDto(BaseModel):
    state_count: int
    silhouette_score: float
    sample_size: int


class DynamicConnectivityStabilityDto(BaseModel):
    repeat_count: int
    seeds: list[int]
    ari_values: list[float]
    mean_ari: float
    min_ari: float


class DynamicConnectivityStatesResponse(BaseModel):
    recording_id: str
    algorithm_version: str
    implementation_version: str
    metric: str
    metric_label: str
    band: str
    band_label: str
    band_range_hz: list[float]
    edge_weight_unit: str = "dimensionless [0,1]"
    sfreq_hz: float
    requested_start_s: float
    requested_end_s: float
    actual_start_s: float
    actual_end_s: float
    window_s: float
    step_s: float
    effective_window_s: float
    effective_step_s: float
    window_samples: int
    step_samples: int
    state_count: int
    standardize_edges: bool
    excluded_constant_edge_count: int
    random_seed: int
    repeat_count: int
    channels: list[str]
    excluded_non_cortical_channels: list[str]
    total_window_count: int
    valid_window_count: int
    unavailable_window_count: int
    valid_duration_s: float
    coverage_ratio: float
    states: list[DynamicConnectivityStateSummaryDto]
    windows: list[DynamicConnectivityWindowRowDto]
    transition_matrix: list[DynamicConnectivityTransitionRowDto]
    silhouette_candidates: list[DynamicConnectivitySilhouetteCandidateDto]
    stability: DynamicConnectivityStabilityDto
    warnings: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
