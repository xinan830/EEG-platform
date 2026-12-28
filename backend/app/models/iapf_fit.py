"""Bounded, read-only inspection of a saved IAPF fit."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.scientific.contracts.iapf_fit import IapfFitMetadata


class IapfFitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    schema_id: Literal["iapf-fit-v1"] = "iapf-fit-v1"
    run_id: str
    recording_id: str
    scientific_version: str
    implementation_identity: str
    status: Literal["available", "not_reached", "unavailable"]
    window_index: int | None = Field(default=None, ge=0)
    metadata: IapfFitMetadata | None = None
    axes: dict[str, list[float]] = Field(default_factory=dict)
    axis_units: dict[str, str] = Field(default_factory=dict)
    arrays: dict[str, list[float]] = Field(default_factory=dict)
    array_units: dict[str, str] = Field(default_factory=dict)
    reason: str | None = None
