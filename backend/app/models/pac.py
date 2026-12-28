"""Pydantic request and response schemas for static Tort MI Phase-Amplitude Coupling (PAC)."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest
from app.scientific.contracts.analysis_defaults import DEFAULT_AMP_FREQS_HZ, DEFAULT_PHASE_FREQS_HZ, PAC_N_PHASE_BINS


PositiveFrequency = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class PacAnalyzeRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    start_s: float = Field(default=0.0, ge=0.0)
    window_s: float = Field(default=60.0, ge=10.0, le=300.0)
    channels: Optional[list[str]] = None
    channel_scope: Literal["all", "selected"] = "all"
    phase_freqs_hz: list[PositiveFrequency] = Field(default_factory=lambda: list(DEFAULT_PHASE_FREQS_HZ), min_length=1, max_length=24)
    amp_freqs_hz: list[PositiveFrequency] = Field(default_factory=lambda: list(DEFAULT_AMP_FREQS_HZ), min_length=1, max_length=24)
    phase_bandwidth_hz: float = Field(default=2.0, gt=0.2, le=10.0)
    amp_bandwidth_hz: Optional[float] = Field(default=None, gt=0.5, le=30.0)
    filter_order: int = Field(default=4, ge=2, le=6)
    n_bins: Literal[18] = PAC_N_PHASE_BINS
    n_surrogates: int = Field(default=200, ge=0, le=1000)
    random_seed: int = Field(default=42, ge=0)
    fdr_alpha: float = Field(default=0.05, gt=0.0, lt=1.0)
    montage_id: Optional[str] = None
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=50.0, gt=0.0)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0)

    @field_validator("phase_freqs_hz", "amp_freqs_hz")
    @classmethod
    def unique_grid(cls, values: list[float]) -> list[float]:
        if len(set(values)) != len(values):
            raise ValueError("PAC_DUPLICATE_FREQUENCY")
        return values

    @field_validator("channels")
    @classmethod
    def unique_channels(cls, values: list[str] | None) -> list[str] | None:
        if values is not None and (not values or any(not v.strip() for v in values)
                or len({v.strip().casefold() for v in values}) != len(values)):
            raise ValueError("PAC_INVALID_CHANNELS")
        return values

    @model_validator(mode="after")
    def ordered_filter(self) -> PacAnalyzeRequest:
        if self.high_hz <= self.low_hz:
            raise ValueError("PAC_INVALID_PREPROCESSING_BAND")
        return self


class PacChannelResultDto(BaseModel):
    channel: str
    mi_matrix: list[list[float | None]]
    p_value_matrix: list[list[float | None]]
    q_value_matrix: list[list[float | None]]
    significant_matrix: list[list[bool]]
    unavailable_reason_matrix: list[list[str | None]]
    inference_status_matrix: list[list[str]]
    tested_cell_count: int
    peak_phase_freq_hz: float | None = None
    peak_amp_freq_hz: float | None = None
    peak_mi: float | None = None
    peak_p_value: float | None = None
    peak_q_value: float | None = None
    peak_significant: bool = False
    peak_phase_histogram: list[float] | None = None
    valid_cell_count: int
    total_cell_count: int


class PacAnalyzeResponse(BaseModel):
    recording_id: str
    algorithm_version: str
    implementation_version: str
    start_s: float
    end_s: float
    sampling_rate_hz: float
    phase_freqs_hz: list[float]
    amp_freqs_hz: list[float]
    n_bins: int
    n_surrogates: int
    random_seed: int
    fdr_alpha: float
    family_size: int
    channel_names: list[str]
    available_cortical_channels: list[str]
    excluded_non_cortical_channels: list[str]
    channels: list[PacChannelResultDto]
    warnings: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
