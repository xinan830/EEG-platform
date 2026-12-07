"""Typed source-voltage discovery contract for physiological identity & artifact reference selection."""
from typing import Literal

from pydantic import BaseModel, Field

PrimaryPhysiologicalType = Literal["eeg", "dedicated_eog", "ecg", "emg", "unconfirmed"]
PhysiologicalSite = Literal["left_eye", "right_eye", "chin", "limb_left", "limb_right"]
SecondaryUse = Literal["eog_proxy"]


class ArtifactReferenceChannel(BaseModel):
    name: str
    unit: str = "V"
    source_key: str = ""
    source_column: int = 0
    primary_type: PrimaryPhysiologicalType = "unconfirmed"
    site: PhysiologicalSite | None = None
    secondary_uses: list[SecondaryUse] = Field(default_factory=list)
    identity_source: str = "unconfirmed"


class ArtifactReferenceCatalogue(BaseModel):
    recording_id: str
    source_sha256: str = ""
    sampling_rate_hz: float
    sample_count: int
    role_fingerprint: str | None = None
    default_eog_channels: list[str] = Field(default_factory=list)
    default_eog_source: str | None = None
    default_ecg_channels: list[str] = Field(default_factory=list)
    channels: list[ArtifactReferenceChannel]


class PreprocessingAnalysisChannels(BaseModel):
    recording_id: str
    channels: list[str]


class ChannelIdentitySelection(BaseModel):
    name: str
    source_column: int | None = None
    primary_type: PrimaryPhysiologicalType
    site: PhysiologicalSite | None = None
    secondary_uses: list[SecondaryUse] = Field(default_factory=list)


class ChannelIdentityUpdate(BaseModel):
    source_sha256: str
    channels: list[ChannelIdentitySelection]
