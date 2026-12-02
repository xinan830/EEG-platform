"""Explicit sample-bound FAA period controls, distinct from rolling trends."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, JsonValue, computed_field


class FaaPeriodStart(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal["faa-period-start-v1"] = "faa-period-start-v1"
    period_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    label: str = Field(min_length=1, max_length=100)
    start_sample: int = Field(ge=0)
    montage_revision: int = Field(ge=0)
    source_scope: Literal["preview", "recording"]
    discard_s: float = Field(default=12., ge=0, lt=1800)
    notch_hz: Literal[50., 60.] | None = 50.


class FaaPeriodFinish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["faa-period-finish-v1"] = "faa-period-finish-v1"
    end_sample: int = Field(gt=0)
    montage_revision: int = Field(ge=0)


class FaaPeriodResult(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal["faa-period-result-v1"] = "faa-period-result-v1"
    acquisition_session_id: str
    period_id: str
    label: str
    state: Literal["collecting", "running", "ready", "unavailable", "interrupted"]
    scientific_identity: Literal["official-faa-v3"] = "official-faa-v3"
    implementation_identity: Literal["faa-period-v1-shared-roles"] = "faa-period-v1-shared-roles"
    source_scope: Literal["preview", "recording"]
    montage_revision: int = Field(ge=0)
    generation: int = Field(gt=0)
    start_sample: int = Field(ge=0)
    end_sample: int = Field(ge=0)
    sampling_rate_hz: float = Field(gt=100)
    discard_s: float = Field(ge=0, lt=1800)
    truncated: bool = False
    channels: list[str] = Field(min_length=2, max_length=2)
    value: float | None = None
    unit: Literal["dimensionless"] = "dimensionless"
    clean_epochs: int = 0
    total_epochs: int = 0
    clean_ratio: float = Field(default=0., ge=0, le=1)
    left_alpha_uv2: float | None = None
    right_alpha_uv2: float | None = None
    failure_code: str | None = None
    message: str | None = None
    provenance: dict[str, JsonValue] = Field(default_factory=dict)

    @computed_field
    @property
    def duration_s(self) -> float:
        return (self.end_sample - self.start_sample) / self.sampling_rate_hz

    @computed_field
    @property
    def analyzed_s(self) -> float:
        return max(0, self.end_sample - self.start_sample - round(self.discard_s * self.sampling_rate_hz)) / self.sampling_rate_hz
