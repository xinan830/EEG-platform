"""Validated API request and response models for FOOOF / specparam v3.1 decomposition."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest


class SpecparamAnalyzeRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    start_s: float = Field(default=0.0, ge=0.0)
    window_s: float = Field(default=30.0, ge=4.0, le=600.0)
    freq_min_hz: float = Field(default=2.0, ge=0.5, le=20.0)
    freq_max_hz: float = Field(default=40.0, ge=8.0, le=100.0)
    aperiodic_mode: Literal["fixed", "knee"] = "fixed"
    max_n_peaks: int = Field(default=5, ge=1, le=12)
    min_peak_height: float = Field(default=0.20, ge=0.0, le=2.0)
    peak_width_min_hz: float = Field(default=1.0, ge=0.2, le=10.0)
    peak_width_max_hz: float = Field(default=8.0, ge=1.0, le=25.0)
    peak_threshold: float = Field(default=2.5, ge=0.5, le=5.0)
    montage_id: Optional[str] = None
    preprocessing: Optional[OfflinePreprocessingRequest] = None
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=50.0, gt=0.0)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0)

    @model_validator(mode="after")
    def validate_bounds(self) -> "SpecparamAnalyzeRequest":
        if self.high_hz <= self.low_hz:
            raise ValueError("高切频率必须大于低切频率")
        if self.freq_max_hz <= self.freq_min_hz + 4.0:
            raise ValueError("拟合高频上限必须比低频下限高至少 4 Hz")
        if self.peak_width_max_hz <= self.peak_width_min_hz:
            raise ValueError("峰宽上限必须大于峰宽下限")
        min_allowed = max(self.low_hz * 1.5, self.low_hz + 0.5)
        if self.freq_min_hz < min_allowed - 1e-9:
            raise ValueError(
                f"拟合低频下限 {self.freq_min_hz:.1f} Hz 与高通滤波 {self.low_hz:.1f} Hz 冲突（至少应 ≥ {min_allowed:.1f} Hz）"
            )
        max_allowed = self.high_hz * 0.9
        if self.freq_max_hz > max_allowed + 1e-9:
            raise ValueError(
                f"拟合高频上限 {self.freq_max_hz:.1f} Hz 超出低通滤波安全上限 {max_allowed:.1f} Hz（lowpass={self.high_hz:.1f} Hz）"
            )
        return self


class SpecparamPeakDto(BaseModel):
    band: str
    color_hex: str
    center_freq_hz: float
    power_log10: float
    bandwidth_hz: float
    sigma_hz: float
    curve_log10: list[float]
    peak_to_residual_ratio: Optional[float] = None
    peak_presence_ratio: Optional[float] = None
    center_frequency_std_hz: Optional[float] = None
    valid_subwindow_count: int = 0
    temporal_stability: Optional[float] = None
    quality_status: str = "unknown"
    quality_flags: list[str] = Field(default_factory=list)


class SpecparamChannelResultDto(BaseModel):
    channel: str
    success: bool
    reason: Optional[str] = None
    offset: Optional[float] = None
    exponent: Optional[float] = None
    knee: Optional[float] = None
    knee_freq_hz: Optional[float] = None
    exponent_ci_low: Optional[float] = None
    exponent_ci_high: Optional[float] = None
    r_squared: Optional[float] = None
    mae: Optional[float] = None
    quality_status: str = "unknown"
    quality_flags: list[str] = Field(default_factory=list)
    signal_quality: str = "unknown"
    aperiodic_quality: str = "unknown"
    periodic_quality: str = "unknown"
    model_quality: str = "unknown"
    reliable_peak_count: int = 0
    transient_peak_count: int = 0
    valid_subwindow_count: int = 0
    original_log10: list[float]
    modeled_log10: list[float]
    aperiodic_log10: list[float]
    flattened_log10: list[float]
    peaks: list[SpecparamPeakDto]


class SpecparamTopomapPointDto(BaseModel):
    channel: str
    x: float
    y: float
    exponent: float


class SpecparamTopomapDto(BaseModel):
    available: bool
    unavailable_reason: Optional[str] = None
    spatial_coverage_ratio: float = 0.0
    min_exponent: float
    max_exponent: float
    mean_exponent: float
    points: list[SpecparamTopomapPointDto]
    grid_width: int
    grid_height: int
    grid_values: list[list[Optional[float]]]


class SpecparamAnalyzeResponse(BaseModel):
    recording_id: str
    requested_start_s: float
    requested_window_s: float
    actual_start_s: float
    actual_end_s: float
    effective_duration_s: float
    sfreq_hz: float
    freq_min_hz: float
    freq_max_hz: float
    requested_freq_min_hz: float
    requested_freq_max_hz: float
    effective_freq_min_hz: float
    effective_freq_max_hz: float
    frequency_resolution_hz: float
    aperiodic_mode: str
    clean_segment_count: int
    total_segment_count: int
    welch_window_s: float
    freqs_hz: list[float]
    channel_names: list[str]
    excluded_non_cortical_channels: list[str]
    channels: list[SpecparamChannelResultDto]
    exponent_topomap: SpecparamTopomapDto
    warnings: list[str]
    algorithm_version: str
    provenance: dict[str, Any]
