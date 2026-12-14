"""Validated API request and response models for EEG microstate analysis."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest


class MicrostatesAnalyzeRequest(BaseModel):
    start_s: float = Field(default=0.0, ge=0.0)
    window_s: float = Field(default=60.0, ge=10.0, le=1800.0)
    n_clusters: int = Field(default=4, ge=4, le=7)
    bandpass: Literal["2-20", "1-40"] = "2-20"
    min_segment_ms: float = Field(default=20.0, ge=0.0, le=100.0)
    smooth_window_ms: float = Field(default=20.0, ge=0.0, le=100.0)
    montage_id: Optional[str] = None
    preprocessing: Optional[OfflinePreprocessingRequest] = None
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=50.0, gt=0.0)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0)

    @model_validator(mode="after")
    def validate_filter_bounds(self) -> "MicrostatesAnalyzeRequest":
        if self.high_hz <= self.low_hz:
            raise ValueError("高切频率必须大于低切频率")
        return self


class MicrostateTopomapPoint(BaseModel):
    channel: str
    x: float
    y: float
    value_uv: float


class MicrostateClassSummary(BaseModel):
    index: int
    label: str
    title: str
    color_hex: str
    gev: float
    mean_duration_ms: float
    occurrence_hz: float
    coverage_ratio: float
    channel_values_uv: list[float]
    points: list[MicrostateTopomapPoint]
    grid_width: int
    grid_height: int
    grid_values: list[list[Optional[float]]]


class MicrostateSegmentRun(BaseModel):
    state: int
    start_ms: float
    end_ms: float


class MicrostatesAnalyzeResponse(BaseModel):
    recording_id: str
    requested_start_s: float
    requested_window_s: float
    actual_start_s: float
    actual_end_s: float
    duration_ms: float
    clean_duration_s: float
    sfreq_raw_hz: float
    sfreq_effective_hz: float
    n_clusters: int
    bandpass: str
    min_segment_ms: float
    smooth_window_ms: float
    channels: list[str]
    excluded_non_cortical_channels: list[str]
    gfp_peak_count: int
    used_gfp_peak_count: int
    max_abs_uv: float
    classes: list[MicrostateClassSummary]
    segments: list[MicrostateSegmentRun]
    gfp_uv: list[float]
    gfp_step_ms: float
    transition_matrix: list[list[float]]
    expected_transition_matrix: list[list[float]]
    transition_matrix_with_self: list[list[float]]
    global_gev: float
    global_mean_duration_ms: float
    transition_frequency_hz: float
    shannon_entropy_bits: float
    dominant_sequence: str
    warnings: list[str]
    algorithm_version: str
    provenance: dict[str, Any]
