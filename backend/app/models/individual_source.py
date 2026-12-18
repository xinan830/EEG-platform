"""Opt-in individual source analysis; distinct from the template surface contract."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .source_localization import SourceLocalizationRequest


class IndividualSourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    analysis: SourceLocalizationRequest
    mri_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    preprocessing_identity: str = Field(min_length=1, max_length=1024)
    montage_snapshot_sha256: str = Field(pattern="^[a-f0-9]{64}$")


class IndividualPeak(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    position_mm: tuple[float, float, float]
    hemi: Literal["lh", "rh"]
    vertex: int
    value: float = Field(gt=0)
    time_s: float | None = None


class IndividualSourceResponse(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    algorithm: Literal["individual-sloreta-v1"] = "individual-sloreta-v1"
    coordinate_frame: Literal["scanner_RAS_mm"] = "scanner_RAS_mm"
    unit: Literal["dimensionless"] = "dimensionless"
    reference: Literal["average_reference_projection"] = "average_reference_projection"
    notice: str = "个体解剖模型研究估计，未经临床验证"
    request_id: str | None
    recording_id: str
    mri_sha256: str
    manifest_sha256: str
    mne_version: str
    preprocessing_identity: str
    montage_snapshot_sha256: str
    channels: list[str]
    sfreq_hz: float
    sample_count: int
    analysis: SourceLocalizationRequest
    rms: IndividualPeak
    mean: IndividualPeak
    frames: list[IndividualPeak | None]
