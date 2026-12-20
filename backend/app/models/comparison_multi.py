"""Pydantic contracts for same-subject cross-recording & multi-window comparison (G3)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.comparison import ComparisonSideRequest

MULTI_COMPARISON_RULE_VERSION = "comparison-multi-v1"


class IdentityCorrectionRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    recording_id: str = Field(min_length=1, max_length=128)
    subject_key: str = Field(min_length=1, max_length=128)
    session_key: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=3, max_length=500)
    verified_by: str = Field(default="researcher", min_length=1, max_length=128)


class IdentityCorrectionResponse(BaseModel):
    recording_id: str
    subject_key: str
    session_key: str
    identity_version: int
    source_sha256_prefix: str
    recorded_at: str


class MultiWindowSideItem(ComparisonSideRequest):
    window_key: str = Field(min_length=1, max_length=64)
    pair_key: str | None = Field(default=None, max_length=64)
    subject_key: str | None = Field(default=None, max_length=128)
    session_key: str | None = Field(default=None, max_length=128)
    project_id: str | None = Field(default=None, max_length=128)


class MultiWindowComparisonPreviewRequest(BaseModel):
    rule_version: str = Field(default=MULTI_COMPARISON_RULE_VERSION)
    pairing_mode: Literal["condition_mean", "paired_windows"] = "condition_mean"
    allow_common_channel_subset: bool = False
    metrics: list[Literal["psd", "rbp", "specparam", "connectivity", "source_localization"]] = Field(
        min_length=1, default_factory=lambda: ["psd", "rbp"]
    )
    condition_a_windows: list[MultiWindowSideItem] = Field(min_length=1, max_length=50)
    condition_b_windows: list[MultiWindowSideItem] = Field(min_length=1, max_length=50)


class MultiWindowComparisonComputeRequest(MultiWindowComparisonPreviewRequest):
    preview_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class MultiWindowEntryDto(BaseModel):
    condition: Literal["A", "B"]
    window_key: str
    pair_key: str | None = None
    recording_key: str
    start_s: float
    end_s: float
    effective_duration_s: float
    status: Literal["valid", "partial", "excluded"]
    exclusion_reason: str | None = None
    metric_errors: dict[str, str] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)
    values: dict[str, float] = Field(default_factory=dict)


class MultiWindowMetricSummaryDto(BaseModel):
    metric: str
    label: str
    unit: str
    delta_unit: str
    status: Literal["comparable", "warning", "blocked"]
    n_valid_a: int
    n_excluded_a: int
    mean_a: float | None = None
    median_a: float | None = None
    sample_std_a: float | None = None
    n_valid_b: int
    n_excluded_b: int
    mean_b: float | None = None
    median_b: float | None = None
    sample_std_b: float | None = None
    delta_mean: float | None = None
    delta_median: float | None = None
    delta_sample_std: float | None = None
    n_pairs: int = 0
    reasons: list[str] = Field(default_factory=list)


class MultiWindowComparisonResponse(BaseModel):
    comparison_id: str
    rule_version: str
    preview_digest: str
    same_recording: bool
    cross_recording_gate_enabled: bool
    pairing_mode: str
    identity_versions: dict[str, int] = Field(default_factory=dict)
    windows: list[MultiWindowEntryDto] = Field(default_factory=list)
    summaries: list[MultiWindowMetricSummaryDto] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
    csv_content: str = ""
    sidecar_json: str = ""
    export_sha256: str = ""
