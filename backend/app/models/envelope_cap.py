"""Typed request, response, diagnostics, and provenance contracts for exploratory envelope CAP."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest


class EnvelopeCapAnalyzeRequest(BaseModel):
    start_s: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    end_s: Optional[float] = Field(default=None, gt=0.0, allow_inf_nan=False)
    band: Literal["delta", "theta", "alpha", "beta", "gamma"] = "alpha"
    envelope_bin_ms: float = Field(default=100.0, ge=20.0, le=1000.0, allow_inf_nan=False)
    standardize_mode: Literal["channel_zscore", "raw_uv"] = "channel_zscore"
    frame_selection_mode: Literal["all_valid", "gfp_quantile"] = "all_valid"
    gfp_quantile: float = Field(default=0.80, gt=0.0, lt=1.0, allow_inf_nan=False)
    state_count: int = Field(default=4, ge=2, le=8)
    random_seed: int = Field(default=42, ge=0, le=2_147_483_647)
    repeat_count: Literal[5] = 5
    montage_id: Optional[str] = None
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)
    low_hz: float = Field(default=1.0, gt=0.0, allow_inf_nan=False)
    high_hz: float = Field(default=50.0, gt=0.0, allow_inf_nan=False)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _validate_bounds(self) -> "EnvelopeCapAnalyzeRequest":
        for name, val in (
            ("start_s", self.start_s),
            ("end_s", self.end_s),
            ("envelope_bin_ms", self.envelope_bin_ms),
            ("gfp_quantile", self.gfp_quantile),
            ("low_hz", self.low_hz),
            ("high_hz", self.high_hz),
            ("notch_hz", self.notch_hz),
        ):
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} 必须为有限数值。")
        if self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("end_s 必须大于 start_s。")
        if self.high_hz <= self.low_hz:
            raise ValueError("high_hz 必须大于 low_hz。")
        return self


class EnvelopeCapBinRowDto(BaseModel):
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
    gfp_uv: float | None = None


class EnvelopeCapTopomapPointDto(BaseModel):
    channel: str
    x: float
    y: float
    value: float


class EnvelopeCapTopomapDto(BaseModel):
    available: bool
    unavailable_reason: str | None = None
    spatial_coverage_ratio: float = 0.0
    min_value: float = 0.0
    max_value: float = 0.0
    mean_value: float = 0.0
    points: list[EnvelopeCapTopomapPointDto] = Field(default_factory=list)
    grid_width: int = 0
    grid_height: int = 0
    grid_values: list[list[float | None]] = Field(default_factory=list)


class EnvelopeCapStateSummaryDto(BaseModel):
    state_id: int
    state_label: str
    bin_count: int
    occupancy: float
    run_count: int
    occurrence_per_valid_min: float
    mean_duration_s: float
    mean_envelope_uv: float
    max_envelope_uv: float
    pattern_uv: list[float]
    pattern_z: list[float | None]
    topomap: EnvelopeCapTopomapDto


class EnvelopeCapTransitionRowDto(BaseModel):
    from_state_id: int
    from_state_label: str
    outgoing_count: int
    probabilities: list[float] | None = None
    unavailable_reason: str | None = None


class EnvelopeCapSilhouetteCandidateDto(BaseModel):
    state_count: int
    silhouette_score: float
    sample_size: int


class EnvelopeCapStabilityDto(BaseModel):
    repeat_count: int
    seeds: list[int]
    ari_values: list[float]
    mean_ari: float
    min_ari: float


class EnvelopeCapAnalyzeResponse(BaseModel):
    recording_id: str
    algorithm_version: str
    implementation_version: str
    band: str
    band_label: str
    band_range_hz: list[float]
    envelope_unit: str = "µV"
    sfreq_hz: float
    requested_start_s: float
    requested_end_s: float
    actual_start_s: float
    actual_end_s: float
    envelope_bin_ms: float
    effective_bin_s: float
    bin_samples: int
    edge_trim_samples: int
    edge_trim_s: float
    standardize_mode: str
    frame_selection_mode: str
    gfp_quantile: float | None = None
    gfp_threshold_uv: float | None = None
    state_count: int
    excluded_constant_channel_count: int
    random_seed: int
    repeat_count: int
    channels: list[str]
    excluded_non_cortical_channels: list[str]
    total_bin_count: int
    valid_bin_count: int
    unavailable_bin_count: int
    valid_duration_s: float
    coverage_ratio: float
    topomap_available: bool
    topomap_unavailable_reason: str | None = None
    states: list[EnvelopeCapStateSummaryDto]
    bins: list[EnvelopeCapBinRowDto]
    transition_matrix: list[EnvelopeCapTransitionRowDto]
    silhouette_candidates: list[EnvelopeCapSilhouetteCandidateDto]
    stability: EnvelopeCapStabilityDto
    warnings: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
