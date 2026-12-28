"""Offline sleep microstructure API contracts."""

from typing import Literal

from pydantic import BaseModel, Field

from app.models.analysis_config import ArtifactRejectionRequest
from app.models.sleep_staging import SleepStagingRequest

SleepEventKind = Literal["spindle", "slow_wave"]
SleepEventStage = Literal["N2", "N3"]


class SleepMicrostructureRequest(BaseModel):
    staging: SleepStagingRequest
    staging_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    artifact_rejection: ArtifactRejectionRequest = Field(default_factory=ArtifactRejectionRequest)


class SleepMicrostructureEvent(BaseModel):
    kind: SleepEventKind
    stage: SleepEventStage
    channel: str
    start_s: float
    peak_s: float
    end_s: float
    duration_s: float
    amplitude_uv: float
    frequency_hz: float | None = None
    negative_peak_uv: float | None = None
    slope_uv_per_s: float | None = None


class SleepMicrostructureStageSummary(BaseModel):
    kind: SleepEventKind
    stage: SleepEventStage
    event_count: int
    valid_minutes: float
    density_per_min: float | None
    mean_duration_s: float | None
    mean_amplitude_uv: float | None


class SleepMicrostructureResponse(BaseModel):
    staging_digest: str
    channel: str
    sampling_rate_hz: float
    scored_duration_s: float
    isolated_rejections: bool = False
    engine_version: str
    events: list[SleepMicrostructureEvent]
    summaries: list[SleepMicrostructureStageSummary]
