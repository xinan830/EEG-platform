"""Validated Pydantic v2 DTOs for offline SpikeNet2 IED candidate screening and review."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_CANDIDATE_RULES_VERSION,
    SPIKENET2_CONTRACT_VERSION,
    SPIKENET2_EQUIVALENCE_MAX_ABS_TOL,
    SPIKENET2_MODEL_SCHEMA_VERSION,
    SPIKENET2_MODEL_SFREQ_HZ,
    SPIKENET2_QUALITY_RULES_VERSION,
    SPIKENET2_TRIAL_STEP_SAMPLES,
    SPIKENET2_WINDOW_SAMPLES,
)

SpikeNet2RunStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
SpikeNet2ReviewStatus = Literal["pending", "confirmed", "excluded"]

_HEX64 = r"^[a-f0-9]{64}$"


class SpikeNet2ModelManifest(BaseModel):
    """Strict manifest for an externalized SpikeNet2 ONNX asset directory."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = SPIKENET2_MODEL_SCHEMA_VERSION
    model_id: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    contract_version: str = SPIKENET2_CONTRACT_VERSION
    quality_rules_version: str = SPIKENET2_QUALITY_RULES_VERSION
    candidate_rules_version: str = SPIKENET2_CANDIDATE_RULES_VERSION
    source_repo: str = Field(min_length=1)
    source_license: str = Field(min_length=1)
    local_research_approved: bool
    redistribution_allowed: bool = False
    source_ckpt_filename: str = Field(min_length=1)
    source_ckpt_sha256: str = Field(pattern=_HEX64)
    onnx_filename: str = Field(min_length=1)
    onnx_sha256: str = Field(pattern=_HEX64)
    onnx_opset: int = Field(ge=11, le=22)
    input_name: str = Field(min_length=1)
    output_name: str = Field(min_length=1)
    input_shape: list[int | str]
    output_shape: list[int | str]
    sfreq_hz: Literal[128] = SPIKENET2_MODEL_SFREQ_HZ
    window_samples: Literal[128] = SPIKENET2_WINDOW_SAMPLES
    default_step_samples: int = Field(default=SPIKENET2_TRIAL_STEP_SAMPLES, ge=1, le=128)
    output_is_sigmoid: Literal[True] = True
    equivalence_verified: bool
    equivalence_max_abs_diff: float = Field(ge=0.0)
    equivalence_tolerance: float = Field(default=SPIKENET2_EQUIVALENCE_MAX_ABS_TOL, gt=0.0)
    self_test_seed: int
    self_test_expected_score: float = Field(ge=0.0, le=1.0)
    conversion_environment: dict[str, str] = Field(default_factory=dict)


class SpikeNet2EligibilityIssueDto(BaseModel):
    code: str
    message: str
    channels: list[str] = Field(default_factory=list)


class SpikeNet2ModelAvailabilityDto(BaseModel):
    available: bool
    code: str
    message: str
    contract_version: str
    model_id: Optional[str] = None
    model_version: Optional[str] = None
    onnx_sha256: Optional[str] = None
    source_ckpt_sha256: Optional[str] = None
    manifest_sha256: Optional[str] = None
    onnxruntime_version: Optional[str] = None
    local_research_approved: bool = False
    redistribution_allowed: bool = False
    self_test_passed: bool = False


class SpikeNet2EligibilityResponse(BaseModel):
    recording_id: str
    is_eligible: bool
    contract_version: str = SPIKENET2_CONTRACT_VERSION
    fixed_sfreq_hz: int = SPIKENET2_MODEL_SFREQ_HZ
    fixed_window_samples: int = SPIKENET2_WINDOW_SAMPLES
    default_step_samples: int = SPIKENET2_TRIAL_STEP_SAMPLES
    source_sfreq_hz: float = Field(ge=0.0)
    duration_s: float = Field(ge=0.0)
    canonical_channels: list[str] = Field(default_factory=list)
    mapped_source_channels: list[str] = Field(default_factory=list)
    alias_map: dict[str, str] = Field(default_factory=dict)
    excluded_channels: list[str] = Field(default_factory=list)
    issues: list[SpikeNet2EligibilityIssueDto] = Field(default_factory=list)
    model: SpikeNet2ModelAvailabilityDto


class SpikeNet2CreateRunRequest(BaseModel):
    """Absolute time bounds, acquisition reference and optional fixed input filter."""

    model_config = ConfigDict(extra="forbid")

    shared_reference_confirmed: bool = Field(default=False, strict=True)
    assume_shared_reference: bool = Field(default=False, strict=True)
    split_peaks: bool = Field(default=False, strict=True)
    bandpass_notch: bool = Field(default=False, strict=True)
    start_s: Optional[float] = Field(default=None, ge=0.0)
    end_s: Optional[float] = Field(default=None, gt=0.0)

    @model_validator(mode="after")
    def _validate_range(self) -> "SpikeNet2CreateRunRequest":
        if self.start_s is not None and self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("end_s must be strictly greater than start_s.")
        return self


class SpikeNet2RunResponse(BaseModel):
    run_id: str
    recording_id: str
    status: SpikeNet2RunStatus
    progress: float = Field(ge=0.0, le=1.0)
    requested_start_s: Optional[float] = None
    requested_end_s: Optional[float] = None
    actual_start_s: Optional[float] = None
    actual_end_s: Optional[float] = None
    actual_start_sample: Optional[int] = None
    actual_end_sample: Optional[int] = None
    valid_window_count: int = Field(default=0, ge=0)
    invalid_window_count: int = Field(default=0, ge=0)
    valid_coverage_s: float = Field(default=0.0, ge=0.0)
    excluded_reasons: dict[str, int] = Field(default_factory=dict)
    inference_key: Optional[str] = None
    contract_version: str = SPIKENET2_CONTRACT_VERSION
    model_version: Optional[str] = None
    onnx_sha256: Optional[str] = None
    quality_mask_version: str = SPIKENET2_QUALITY_RULES_VERSION
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: str
    updated_at: str
    execution_snapshot: dict[str, Any] | None = None


class SpikeNet2SuppressedChannelDto(BaseModel):
    channel: str
    reason: Literal["below_min_uv", "above_max_uv"]


class SpikeNet2WindowScoreDto(BaseModel):
    window_index: int = Field(ge=0)
    start_s: float = Field(ge=0.0)
    end_s: float = Field(gt=0.0)
    raw_start_sample: int = Field(ge=0)
    raw_end_sample: int = Field(gt=0)
    score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    is_valid: bool
    invalid_reason: Optional[str] = None
    suppressed_channel_count: int = Field(default=0, ge=0)
    suppressed_channels: list[SpikeNet2SuppressedChannelDto] = Field(default_factory=list)


class SpikeNet2CreateCandidateVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    split_peaks: bool = Field(default=False, strict=True)
    generation_threshold: float = Field(ge=0.0, le=1.0)
    merge_gap_s: float = Field(ge=0.0, le=30.0)
    max_suppressed_channels: int = Field(default=36, ge=0, le=36)


class SpikeNet2CandidateVersionDto(BaseModel):
    version_id: str
    run_id: str
    rules_version: str = SPIKENET2_CANDIDATE_RULES_VERSION
    generation_threshold: float = Field(ge=0.0, le=1.0)
    merge_gap_s: float = Field(ge=0.0, le=30.0)
    max_suppressed_channels: int = Field(ge=0, le=36)
    candidate_count: int = Field(ge=0)
    confirmed_count: int = Field(default=0, ge=0)
    excluded_count: int = Field(default=0, ge=0)
    valid_coverage_min: Optional[float] = Field(default=None, ge=0.0)
    candidate_density_per_min: Optional[float] = Field(default=None, ge=0.0)
    confirmed_density_per_min: Optional[float] = Field(default=None, ge=0.0)
    created_at: str


class SpikeNet2CandidateEventDto(BaseModel):
    event_id: str
    version_id: str
    run_id: str
    span_start_s: float = Field(ge=0.0)
    span_end_s: float = Field(gt=0.0)
    representative_time_s: float = Field(ge=0.0)
    representative_window_index: int = Field(ge=0)
    peak_score: float = Field(ge=0.0, le=1.0)
    window_count: int = Field(ge=1)
    review_status: SpikeNet2ReviewStatus = "pending"
    review_revision: int = Field(default=0, ge=0)
    note: Optional[str] = None


class SpikeNet2CandidatePageResponse(BaseModel):
    version: SpikeNet2CandidateVersionDto
    display_min_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    total_candidates: int = Field(ge=0)
    filtered_count: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    items: list[SpikeNet2CandidateEventDto] = Field(default_factory=list)


class SpikeNet2ReviewPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    status: SpikeNet2ReviewStatus
    note: Optional[str] = Field(default=None, max_length=2000)


class SpikeNet2ReviewRevisionDto(BaseModel):
    event_id: str
    revision: int = Field(ge=1)
    status: SpikeNet2ReviewStatus
    note: Optional[str] = None
    updated_at: str


class SpikeNet2ExportMetadataDto(BaseModel):
    recording_id: str
    run_id: str
    candidate_version_id: str
    rules_version: str = SPIKENET2_CANDIDATE_RULES_VERSION
    contract_version: str
    model_version: str
    onnx_sha256: str
    inference_key: str
    quality_mask_version: str
    generation_threshold: float
    merge_gap_s: float
    max_suppressed_channels: int = Field(default=36, ge=0, le=36)
    display_min_score: Optional[float] = None
    time_unit: str = "s"
    valid_coverage_s: float
    valid_coverage_min: Optional[float] = None
    excluded_reasons: dict[str, int] = Field(default_factory=dict)
    include_free_notes: bool = False
    include_paths_or_identity: bool = False


class SpikeNet2ExportResponse(BaseModel):
    metadata: SpikeNet2ExportMetadataDto
    total_candidates: int = Field(ge=0)
    filtered_count: int = Field(ge=0)
    confirmed_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    items: list[SpikeNet2CandidateEventDto] = Field(default_factory=list)


class IedSleepEpoch(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    stage: Literal["W", "R", "N1", "N2", "N3"]


class IedSleepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recording_id: str
    staging_digest: str = Field(pattern=_HEX64)
    epochs: list[IedSleepEpoch] = Field(min_length=1, max_length=100000)

    @model_validator(mode="after")
    def ordered(self):
        end = 0.0
        for ep in self.epochs:
            if ep.start_s < end or ep.end_s <= ep.start_s:
                raise ValueError("分期区间必须递增且不重叠")
            end = ep.end_s
        return self


class IedStageSummary(BaseModel):
    stage: str
    coverage_s: float
    candidates: int
    confirmed: int
    candidates_per_min: float | None
    confirmed_per_min: float | None
