"""Versioned request and response models for A/B EEG comparison."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest

COMPARISON_RULE_VERSION = "eeg-comparison-v1"
ComparisonMetricId = Literal["psd", "rbp", "specparam", "connectivity", "source_localization"]
ComparisonStatus = Literal["comparable", "warning", "blocked"]


class ComparisonSideRequest(BaseModel):
    """Explicit A or B frozen analysis request specification."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    recording_id: str = Field(min_length=1)
    condition_label: str = Field(default="条件", min_length=1, max_length=64)
    start_s: float = Field(ge=0.0)
    end_s: float = Field(gt=0.0)
    montage_id: str = Field(min_length=1)
    selected_reference: str = Field(min_length=1)
    channel_names: list[str] = Field(min_length=1)
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=40.0, gt=0.0)
    notch_hz: float | None = Field(default=50.0, gt=0.0)
    band: Literal["delta", "theta", "alpha", "beta", "gamma", "low_gamma", "broadband", "custom", "unselected"] = "alpha"
    custom_low_hz: float | None = Field(default=None, gt=0)
    custom_high_hz: float | None = Field(default=None, gt=0)
    specparam_max_peaks: int = Field(default=5, ge=1, le=12)
    expected_source_sha256: str | None = None
    connectivity_metric: Literal["plv", "wpli", "coherence"] = "wpli"
    specparam_freq_min_hz: float = Field(default=2.0, gt=0.0)
    specparam_freq_max_hz: float = Field(default=40.0, gt=0.0)
    specparam_mode: Literal["fixed", "knee"] = "fixed"
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)
    source_snapshot_digest: str | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> "ComparisonSideRequest":
        if self.band == "custom" and not (self.custom_low_hz and self.custom_high_hz
                                          and self.custom_high_hz > self.custom_low_hz):
            raise ValueError("自定义频段需要明确的上下界")
        for name, val in (
            ("start_s", self.start_s),
            ("end_s", self.end_s),
            ("low_hz", self.low_hz),
            ("high_hz", self.high_hz),
            ("notch_hz", self.notch_hz),
            ("specparam_freq_min_hz", self.specparam_freq_min_hz),
            ("specparam_freq_max_hz", self.specparam_freq_max_hz),
        ):
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} 必须为有限数值。")
        if self.end_s <= self.start_s:
            raise ValueError("结束时间必须严格大于开始时间。")
        if self.high_hz <= self.low_hz:
            raise ValueError("高切频率必须大于低切频率。")
        if self.specparam_freq_max_hz <= self.specparam_freq_min_hz:
            raise ValueError("Specparam 拟合上限必须大于下限。")
        cleaned = [ch.strip() for ch in self.channel_names if ch and ch.strip()]
        if len(cleaned) != len(self.channel_names) or len(set(cleaned)) != len(cleaned):
            raise ValueError("通道列表必须非空且无重复。")
        return self


class ComparisonPreviewRequest(BaseModel):
    """Read-only comparability preview request for A vs B."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    side_a: ComparisonSideRequest
    side_b: ComparisonSideRequest
    metrics: list[ComparisonMetricId] = Field(min_length=1)
    rule_version: str = Field(default=COMPARISON_RULE_VERSION)
    allow_common_channel_subset: bool = False
    confirm_missing_subject_same_person: bool = False


class ComparisonComputeRequest(ComparisonPreviewRequest):
    """Server-verified execution request for A vs B comparison."""

    preview_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

class ComparisonSideSummaryDto(BaseModel):
    """Resolved server-side evidence summary for one side."""

    recording_id: str
    condition_label: str
    source_sha256: str
    montage_id: str
    selected_reference: str
    effective_reference: str
    requested_start_s: float
    requested_end_s: float
    effective_start_s: float
    effective_end_s: float
    duration_s: float
    sfreq_hz: float
    channel_count: int
    effective_channels: list[str]
    preprocessing_identity: str
    interpolated_channels: list[str] = Field(default_factory=list)
    input_evidence: dict[str, Any] = Field(default_factory=dict)
    project_key: str | None = None
    subject_key: str | None = None


class ComparisonMetricResultDto(BaseModel):
    """Per-metric comparability status, reasons, and B-A numeric delta payload."""

    metric: ComparisonMetricId
    status: ComparisonStatus
    reasons: list[str] = Field(default_factory=list)
    unit: str
    direction: Literal["B-A"] = "B-A"
    summary: dict[str, Any] = Field(default_factory=dict)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    payload: dict[str, Any] | None = None


class ComparisonPreviewResponse(BaseModel):
    """Comparability preview response prior to full compute."""

    comparison_id: str
    request_id: str | None = None
    rule_version: str = COMPARISON_RULE_VERSION
    preview_digest: str
    same_recording: bool
    subject_verification: str
    overlap_notice: str | None = None
    side_a_summary: ComparisonSideSummaryDto
    side_b_summary: ComparisonSideSummaryDto
    metrics: list[ComparisonMetricResultDto]


class ComparisonComputeResponse(ComparisonPreviewResponse):
    """Full A/B/B-A comparison response with lossless CSV and JSON provenance."""

    csv_content: str
    sidecar_json: str
    export_sha256: str
