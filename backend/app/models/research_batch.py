"""Pydantic contracts for versioned research batch recipes & scientific reports (G5)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.analysis_config import OfflinePreprocessingRequest

RESEARCH_RECIPE_VERSION = "research-recipe-v1"
BatchItemStatus = Literal["queued", "running", "succeeded", "failed", "blocked", "cancelled"]
BatchMetricId = Literal["psd", "rbp", "signal_quality", "comparison_ab"]


class ResearchRecipeSpec(BaseModel):
    recipe_id: str = Field(default="default-research", min_length=1, max_length=128)
    recipe_version: Literal["research-recipe-v1"] = RESEARCH_RECIPE_VERSION
    metrics: list[BatchMetricId] = Field(default_factory=lambda: ["psd", "rbp", "signal_quality"], min_length=1)
    band: Literal["delta", "theta", "alpha", "beta", "gamma", "broadband"] = "alpha"
    unit_policy: str = Field(default="uV^2/Hz | % | pp | dB")
    window_start_s: float = Field(default=10.0, ge=0.0)
    window_end_s: float = Field(default=30.0, gt=0.0)
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=40.0, gt=0.0)
    notch_hz: float | None = Field(default=50.0, gt=0.0)
    selected_reference: str = Field(default="REF", min_length=1)
    quality_policy: str = Field(default="strict_no_auto_reject")
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)
    output_fields: list[str] = Field(default_factory=lambda: ["value", "unit", "status", "effective_duration_s", "missing_reason"])


class ResearchBatchItemInput(BaseModel):
    recording_id: str = Field(min_length=1, max_length=128)
    subject_key: str = Field(default="anon_subj", min_length=1, max_length=64)
    session_key: str = Field(default="ses_01", min_length=1, max_length=64)
    condition_label: str = Field(default="A", min_length=1, max_length=64)
    window_key: str = Field(default="w1", min_length=1, max_length=64)
    montage_id: str | None = None
    comparison_start_s: float | None = Field(default=None, ge=0)
    window_start_s: float | None = Field(default=None, ge=0.0)
    window_end_s: float | None = Field(default=None, gt=0.0)


class ResearchBatchCreateRequest(BaseModel):
    recipe: ResearchRecipeSpec = Field(default_factory=ResearchRecipeSpec)
    items: list[ResearchBatchItemInput] = Field(min_length=1, max_length=200)
    max_workers: int = Field(default=2, ge=1, le=4)
    execute_immediately: bool = True


class ResearchBatchItemState(BaseModel):
    batch_id: str
    item_key: str
    recording_id: str
    anonymous_recording_key: str
    subject_key: str
    session_key: str
    condition_label: str
    window_key: str
    metric: BatchMetricId
    input_digest: str
    recipe_version: str
    attempt: int = 1
    status: BatchItemStatus
    failure_code: str | None = None
    failure_reason: str | None = None
    output_sha256: str | None = None
    published_snapshot_id: str | None = None


class ResearchBatchSummaryResponse(BaseModel):
    batch_id: str
    recipe_version: str
    recipe_sha256: str
    total_requested: int
    deduplicated_count: int
    unique_item_count: int
    status_counts: dict[str, int]
    items: list[ResearchBatchItemState]
    long_csv: str = ""
    wide_csv: str = ""
    column_dictionary: list[dict[str, str]] = Field(default_factory=list)
    sidecar_json: str = ""
    report_html: str = ""
    report_markdown: str = ""
    export_sha256: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
