"""Validated API request and response models for EEG functional connectivity."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest


class ConnectivityWindowRequest(BaseModel):
    start_s: float = Field(default=0.0, ge=0.0)
    window_s: float = Field(default=30.0, ge=2.0, le=300.0)
    metric: Literal["wpli", "coherence", "plv"] = "wpli"
    band: Literal["delta", "theta", "alpha", "beta", "gamma"] = "alpha"
    montage_id: Optional[str] = None
    preprocessing: Optional[OfflinePreprocessingRequest] = None
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=50.0, gt=0.0)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0)

    @model_validator(mode="after")
    def validate_filter_bounds(self) -> "ConnectivityWindowRequest":
        if self.high_hz <= self.low_hz:
            raise ValueError("高切频率必须大于低切频率")
        return self


class ConnectivityEdge(BaseModel):
    source: str
    target: str
    weight: float = Field(ge=0.0, le=1.0)


class ConnectivityHub(BaseModel):
    channel: str
    weighted_degree: float = Field(ge=0.0)
    mean_strength: float = Field(ge=0.0, le=1.0)
    strongest_partner: str | None
    strongest_weight: float | None = Field(ge=0.0, le=1.0)


class ConnectivityWindowResponse(BaseModel):
    recording_id: str
    metric: str
    metric_label: str
    band: str
    band_label: str
    band_range_hz: list[float]
    requested_start_s: float
    requested_window_s: float
    actual_start_s: float
    actual_end_s: float
    sfreq_hz: float
    channels: list[str]
    excluded_non_cortical_channels: list[str]
    excluded_unusable_channels: list[str]
    matrix: list[list[float]]
    edges: list[ConnectivityEdge]
    hubs: list[ConnectivityHub]
    mean_strength: float
    max_strength: float
    epoch_count: int
    clean_epoch_count: int
    epoch_s: float
    algorithm_version: str
    provenance: dict[str, Any]
