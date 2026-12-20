"""Request and response models for EEG Signal Quality Assessment Center (Phase 2)."""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest
from app.scientific.primitives.signal_quality import SIGNAL_QUALITY_ALGORITHM_VERSION, THRESHOLD_VERSION


class SignalQualityDictionaryResponse(BaseModel):
    algorithm_version: str = SIGNAL_QUALITY_ALGORITHM_VERSION
    threshold_version: str = THRESHOLD_VERSION
    metrics: list[dict[str, Any]]


class SignalQualityAssessRequest(BaseModel):
    """Assess raw vs processed EEG signal quality on a half-open [start_s, end_s) selection."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    start_s: float = Field(default=0.0, ge=0.0)
    end_s: float | None = Field(default=None, gt=0.0)
    montage_id: str | None = None
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=50.0, gt=0.0)
    notch_hz: float | None = Field(default=50.0, gt=0.0)
    window_s: float = Field(default=4.0, ge=2.0, le=30.0)
    step_s: float = Field(default=2.0, ge=0.5, le=15.0)
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)

    @model_validator(mode="after")
    def _validate(self) -> "SignalQualityAssessRequest":
        if self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("结束时间必须严格大于开始时间。")
        if self.high_hz <= self.low_hz:
            raise ValueError("低通截止频率必须大于高通截止频率。")
        if self.step_s > self.window_s:
            raise ValueError("步长不能大于窗口长度。")
        for name, val in (("start_s", self.start_s), ("end_s", self.end_s), ("low_hz", self.low_hz),
                          ("high_hz", self.high_hz), ("notch_hz", self.notch_hz)):
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} 必须为有限数值。")
        return self


class SignalQualityWindowCellDto(BaseModel):
    window_index: int
    start_sample: int
    end_sample: int
    start_s: float
    end_s: float
    coverage_ratio: float
    missing_ratio: float
    flatline: bool
    raw_ptp_uv: float | None = None
    processed_ptp_uv: float | None = None
    raw_line_noise_db: float | None = None
    raw_line_noise_reason: str | None = None
    flags: list[str] = Field(default_factory=list)


class SignalQualityChannelSummaryDto(BaseModel):
    channel: str
    role: str
    is_interpolated: bool = False
    is_excluded_after_preprocessing: bool = False
    raw_available_samples: int
    missing_samples: int
    rejected_samples: int
    interpolated_samples: int
    effective_samples: int
    common_valid_samples: int
    raw_available_duration_s: float
    rejected_duration_s: float
    interpolated_duration_s: float
    effective_duration_s: float
    raw_coverage_ratio: float
    effective_coverage_ratio: float
    missing_ratio: float
    flatline_ratio: float | None = None
    raw_max_ptp_uv: float | None = None
    processed_max_ptp_uv: float | None = None
    raw_line_noise_db: float | None = None
    raw_line_noise_reason: str | None = None
    processed_line_noise_db: float | None = None
    processed_line_noise_reason: str | None = None
    line_noise_delta_db: float | None = None
    suspected_emg: dict[str, Any] = Field(default_factory=dict)
    suspected_eog: dict[str, Any] = Field(default_factory=dict)
    suspected_bridging: dict[str, Any] = Field(default_factory=dict)
    windows: list[SignalQualityWindowCellDto] = Field(default_factory=list)


class SignalQualityAssessResponse(BaseModel):
    recording_id: str
    recording_key: str
    algorithm_version: str = SIGNAL_QUALITY_ALGORITHM_VERSION
    threshold_version: str
    sfreq_hz: float
    requested_start_s: float
    requested_end_s: float
    effective_start_s: float
    effective_end_s: float
    start_sample: int
    end_sample: int
    window_s: float
    step_s: float
    channel_names: list[str]
    excluded_non_cortical_channels: list[str] = Field(default_factory=list)
    channels: list[SignalQualityChannelSummaryDto]
    interpretation_notice: str
    provenance: dict[str, Any] = Field(default_factory=dict)
    csv_content: str
    evidence_json: str
    export_sha256: str
