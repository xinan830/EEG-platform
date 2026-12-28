"""Validated API request and response models for offline EEG sleep staging."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, computed_field

from app.core.provenance import sha256_json

CanonicalSleepStage = Literal["W", "N1", "N2", "N3", "R"]
SleepModalityMode = Literal[
    "eeg_eog_emg",
    "eeg_eog_proxy_emg",
    "eeg_eog",
    "eeg_eog_proxy",
    "eeg_emg",
    "eeg_only",
]


class SleepStagingChannelCandidate(BaseModel):
    name: str
    primary_type: str
    site: Optional[str] = None
    is_eog_proxy: bool = False
    source_key: str
    identity_source: Optional[str] = None


class SleepStagingOptionsResponse(BaseModel):
    recording_id: str
    montage_id: Optional[str] = None
    duration_s: float = Field(ge=0.0)
    sampling_rate_hz: float = Field(ge=0.0)
    epoch_count: int = Field(ge=0)
    epoch_duration_s: float = 30.0
    trailing_unscored_s: float = Field(ge=0.0)
    is_eligible: bool
    blocking_code: Optional[str] = None
    blocking_message: Optional[str] = None
    eeg_channels: list[SleepStagingChannelCandidate] = Field(default_factory=list)
    eog_channels: list[SleepStagingChannelCandidate] = Field(default_factory=list)
    emg_channels: list[SleepStagingChannelCandidate] = Field(default_factory=list)
    recommended_eeg_channel: Optional[str] = None
    recommended_eog_source_key: Optional[str] = None
    recommended_emg_source_key: Optional[str] = None
    predicted_modality_mode: Optional[SleepModalityMode] = None
    warnings: list[str] = Field(default_factory=list)


class SleepReview(BaseModel):
    original_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    first_epoch: int = Field(ge=0)
    end_exclusive: int = Field(gt=0)
    corrections: dict[int, CanonicalSleepStage] = Field(default_factory=dict)


class SleepStagingRequest(BaseModel):
    review: SleepReview | None = None
    montage_id: Optional[str] = None
    eeg_channel: Optional[str] = None
    eog_source_key: Optional[str] = None
    emg_source_key: Optional[str] = None


class SleepStagingEpoch(BaseModel):
    epoch_index: int = Field(ge=0)
    start_s: float = Field(ge=0.0)
    end_s: float = Field(gt=0.0)
    quality_flags: list[str] = Field(default_factory=list)
    original_stage: CanonicalSleepStage | None = None
    stage: CanonicalSleepStage
    confidence: float = Field(ge=0.0, le=1.0)
    probabilities: dict[CanonicalSleepStage, float]


class SleepStagingStatistics(BaseModel):
    epoch_count: int = Field(ge=1)
    epoch_duration_s: float = 30.0
    tib_min: float = Field(ge=0.0)
    spt_min: Optional[float] = Field(default=None, ge=0.0)
    tst_min: float = Field(ge=0.0)
    waso_min: Optional[float] = Field(default=None, ge=0.0)
    sleep_efficiency_pct: float = Field(ge=0.0, le=100.0)
    sleep_maintenance_efficiency_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    sleep_onset_latency_min: Optional[float] = Field(default=None, ge=0.0)
    rem_latency_min: Optional[float] = Field(default=None, ge=0.0, description="Minutes from recording start to first REM epoch.")
    stage_durations_min: dict[CanonicalSleepStage, float]
    stage_percentages: dict[CanonicalSleepStage, float]
    percentage_denominators: dict[str, str] = Field(
        default_factory=lambda: {
            "W": "TIB",
            "N1": "TST",
            "N2": "TST",
            "N3": "TST",
            "R": "TST",
        }
    )


class SleepStagingProvenance(BaseModel):
    algorithm_version: str
    engine_name: str
    engine_version: str
    lightgbm_version: Optional[str] = None
    classifier_model_id: str
    classifier_sha256: str
    modality_mode: SleepModalityMode
    eeg_channel: str
    eeg_source_key: str
    eog_channel: Optional[str] = None
    eog_source_key: Optional[str] = None
    eog_channel_role: Optional[str] = None
    emg_channel: Optional[str] = None
    emg_source_key: Optional[str] = None
    montage_id: Optional[str] = None
    analysis_reference: Optional[str] = None
    source_sha256: str
    signal_view_sha256: Optional[str] = None
    role_fingerprint: Optional[str] = None
    sampling_rate_hz: float
    signal_unit: Literal["V"] = "V"
    epoch_count: int
    trailing_unscored_s: float
    median_std_uv: dict[str, float] = Field(default_factory=dict)
    calibration: list[str] = Field(default_factory=list)
    preprocessing_note: str
    warnings: list[str] = Field(default_factory=list)


class SleepStagingResponse(BaseModel):
    review: SleepReview | None = None
    recording_id: str
    epochs: list[SleepStagingEpoch]
    statistics: SleepStagingStatistics
    provenance: SleepStagingProvenance
    execution_snapshot: dict[str, Any] | None = None

    @computed_field
    @property
    def staging_digest(self) -> str:
        identity = self.provenance.model_dump(exclude={"warnings", "preprocessing_note"})
        return sha256_json({
            "recording_id": self.recording_id,
            "provenance": identity,
            "review": self.review.model_dump(mode="json") if self.review else None,
            "epochs": [(ep.start_s, ep.end_s, ep.stage) for ep in self.epochs],
        })
