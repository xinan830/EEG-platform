"""Versioned Pydantic v2 contracts for standard-template 3D EEG source localization."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest

SOURCE_METHOD_SLORETA = "sLORETA"
SOURCE_LOCALIZATION_DISPLAY_CONTRACT = "template-source-full-window-f32-v1"
SOLVER_EFFECTIVE_REFERENCE = "average_reference_projection"
MAX_SOURCE_LOCALIZATION_DURATION_S = 60.0


class SourceLocalizationGateResponse(BaseModel):
    """Structured availability and scientific-gate inspection payload."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    gate_version: str
    available: bool
    assets_verified: bool
    license_verified: bool
    geometry_verified: bool
    scientific_validation_passed: bool
    code: str
    message: str
    boundary_notice: str
    model_id: str | None = None
    model_version: str | None = None
    manifest_sha256: str | None = None
    asset_dir: str
    missing_assets: list[str] = Field(default_factory=list)
    network_fetch_allowed: bool = False


class SourceLocalizationRequest(BaseModel):
    """Explicitly bound request contract; never silently substitutes default montage."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    start_s: float = Field(..., ge=0.0)
    end_s: float = Field(..., gt=0.0)
    montage_id: str = Field(..., min_length=1, max_length=128)
    selected_reference: str = Field(..., min_length=1, max_length=512)
    channel_names: list[str] = Field(..., min_length=19, max_length=64)
    method: Literal["sLORETA"] = SOURCE_METHOD_SLORETA
    max_time_points: int = Field(default=12, ge=1, le=25)
    snr: float = Field(default=3.0)
    target_sfreq_hz: float | None = Field(default=250.0, ge=64.0, le=2000.0)
    low_hz: float = Field(default=1.0, gt=0.0)
    high_hz: float = Field(default=40.0, gt=0.0)
    notch_hz: float | None = Field(default=50.0, gt=0.0)
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)

    @model_validator(mode="after")
    def _validate_bounds(self) -> "SourceLocalizationRequest":
        for name, val in (
            ("start_s", self.start_s),
            ("end_s", self.end_s),
            ("snr", self.snr),
            ("target_sfreq_hz", self.target_sfreq_hz),
            ("low_hz", self.low_hz),
            ("high_hz", self.high_hz),
            ("notch_hz", self.notch_hz),
        ):
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} 必须为有限数值。")
        if self.end_s <= self.start_s:
            raise ValueError("结束时间必须严格大于开始时间。")
        if (self.end_s - self.start_s) > MAX_SOURCE_LOCALIZATION_DURATION_S:
            raise ValueError(f"单次源定位分析时长不得超过 {MAX_SOURCE_LOCALIZATION_DURATION_S:.0f} 秒。")
        if self.high_hz <= self.low_hz:
            raise ValueError("high_hz 必须严格大于 low_hz。")
        if not math.isclose(self.snr, 3.0, rel_tol=0.0, abs_tol=1e-9):
            raise ValueError("首版模板源定位仅开放经预注册验证的冻结正则参数 snr=3.0。")
        if self.target_sfreq_hz is not None and self.target_sfreq_hz <= 2.0 * self.high_hz:
            raise ValueError(
                f"target_sfreq_hz ({self.target_sfreq_hz:.1f} Hz) 必须严格大于 2 * high_hz ({2.0 * self.high_hz:.1f} Hz)。"
            )
        if not self.montage_id.strip() or not self.selected_reference.strip():
            raise ValueError("必须显式指定 montage_id 与 selected_reference。")
        cleaned = [ch.strip() for ch in self.channel_names if ch and ch.strip()]
        if len(cleaned) != len(self.channel_names) or len(set(cleaned)) != len(cleaned):
            raise ValueError("分析通道快照必须非空且无重复通道名称。")
        return self


class SourceLocalizationFrameDto(BaseModel):
    """Single absolute-time cortical estimate summary frame."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    time_s: float
    actual_time_s: float | None = None
    sample_index: int = Field(..., ge=0)
    available: bool
    reason: str | None = None
    peak_hemi: Literal["lh", "rh"] | None = None
    peak_vertex_index: int | None = Field(default=None, ge=0, le=10241)
    peak_position_mm: list[float] | None = None
    peak_value: float | None = None
    values_f32_b64: str | None = None


class SourceLocalizationProvenanceDto(BaseModel):
    """Full scientific, preprocessing, and asset provenance for reproducibility."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    algorithm_version: str
    display_contract: Literal["template-source-full-window-f32-v1"] = SOURCE_LOCALIZATION_DISPLAY_CONTRACT
    model_id: str
    model_version: str
    gate_version: str
    mne_version: str
    method: str
    unit: str
    surface_id: str
    vertex_mapping_id: str
    display_surface_sha256: str
    display_mesh_id: str
    display_mesh_version: str
    display_mapping_id: str
    display_mapping_asset_sha256: str
    coordinate_frame: str
    lh_vertex_count: int
    rh_vertex_count: int
    selected_montage_id: str
    montage_snapshot_sha256: str | None = None
    selected_recording_reference: str
    requested_recording_reference: str | None = None
    effective_solver_reference: str
    effective_channels: list[str]
    channel_label_map: dict[str, str] = Field(default_factory=dict)
    excluded_channels: list[str]
    requested_start_s: float
    requested_end_s: float
    effective_start_s: float
    effective_end_s: float
    low_hz: float
    high_hz: float
    notch_hz: float | None = None
    bad_channel_policy: str = "none"
    artifact_rejection_policy: str = "none"
    preprocessing_strategy: str
    artifact_removal_requested: str = "none"
    artifact_removal_method: str = "none"
    artifact_removal_applied: bool = False
    artifact_removal_reason: str | None = None
    ica_applied: bool
    ica_review_model_fingerprint: str | None = None
    ica_decision_digest: str | None = None
    preprocessing_identity: str = ""
    source_recording_sha256: str | None = None
    backend_implementation_version: str
    original_sfreq_hz: float
    effective_sfreq_hz: float
    resampling_applied: bool
    clean_sample_ratio: float
    annotated_artifact_ratio: float = 0.0
    noise_cov_source: str
    snr: float
    loose: float
    depth: float
    boundary_notice: str
    asset_manifest_sha256: str


class SourceLocalizationResponse(BaseModel):
    """Versioned API response for template cortical source estimation."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    recording_id: str
    request_id: str | None = None
    available: bool
    code: str
    message: str
    boundary_notice: str
    start_s: float
    end_s: float
    frames: list[SourceLocalizationFrameDto] = Field(default_factory=list)
    summary_values_f32_b64: str | None = None
    peak_hemi: Literal["lh", "rh"] | None = None
    peak_vertex_index: int | None = Field(default=None, ge=0, le=10241)
    peak_position_mm: list[float] | None = None
    peak_value: float | None = None
    spatial_dispersion_mm: float | None = None
    warnings: list[str] = Field(default_factory=list)
    provenance: SourceLocalizationProvenanceDto | None = None
