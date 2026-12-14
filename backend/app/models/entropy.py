"""Pydantic request and response schemas for EEG Entropy & Complexity Map."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.analysis_config import OfflinePreprocessingRequest


class EntropyAnalyzeRequest(BaseModel):
    start_s: float = Field(default=0.0, ge=0.0)
    window_s: float = Field(default=60.0, ge=10.0, le=600.0)
    segment_window_s: float = Field(default=10.0, ge=4.0, le=60.0)
    segment_step_s: float = Field(default=5.0, ge=1.0, le=30.0)
    min_valid_windows: int = Field(default=3, ge=1, le=50)
    perm_order: int = Field(default=3, ge=3, le=6)
    perm_delay: int = Field(default=1, ge=1, le=5)
    spectral_low_hz: float = Field(default=1.0, gt=0.0)
    spectral_high_hz: float = Field(default=40.0, gt=1.0)
    montage_id: Optional[str] = None
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=50.0, gt=0.0)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0)


class EntropyMetricSummaryDto(BaseModel):
    available: bool
    quality_status: str
    unavailable_reason: str | None = None
    valid_window_count: int
    total_window_count: int
    median: float | None = None
    q25: float | None = None
    q75: float | None = None
    iqr: float | None = None
    min_value: float | None = None
    max_value: float | None = None


class EntropyChannelResultDto(BaseModel):
    channel: str
    permutation_entropy: EntropyMetricSummaryDto
    spectral_entropy: EntropyMetricSummaryDto


class EntropyTopomapPointDto(BaseModel):
    channel: str
    x: float
    y: float
    value: float


class EntropyTopomapDto(BaseModel):
    metric: str
    available: bool = False
    unavailable_reason: str | None = None
    spatial_coverage_ratio: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    mean_value: float | None = None
    points: list[EntropyTopomapPointDto] = Field(default_factory=list)
    grid_width: int = 0
    grid_height: int = 0
    grid_values: list[list[float | None]] = Field(default_factory=list)


class EntropyAnalyzeResponse(BaseModel):
    recording_id: str
    algorithm_version: str
    implementation_version: str
    antropy_version: str
    start_s: float
    end_s: float
    sampling_rate_hz: float
    segment_window_s: float
    segment_step_s: float
    min_valid_windows: int
    total_window_count: int
    channel_names: list[str]
    excluded_non_cortical_channels: list[str]
    channels: list[EntropyChannelResultDto]
    permutation_topomap: EntropyTopomapDto
    spectral_topomap: EntropyTopomapDto
    warnings: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
