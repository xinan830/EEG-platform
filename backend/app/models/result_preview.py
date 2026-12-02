"""Paged projections of saved structured results; metadata describes the original artifact."""

from pydantic import BaseModel, Field, JsonValue

from app.models.run import RunArtifact


class StructuredResultPreview(BaseModel):
    run_id: str
    artifact: RunArtifact
    output: dict[str, JsonValue] | None
    channel_order: list[str]
    requested_range: dict[str, float] | None
    actual_range: dict[str, float] | None
    axes: dict[str, JsonValue]
    axis_metadata: dict[str, dict[str, JsonValue]]
    arrays: dict[str, JsonValue]
    array_metadata: dict[str, dict[str, JsonValue]]
    windows: list[dict[str, JsonValue]]
    window_state_counts: dict[str, int]
    quality: JsonValue = None
    spectral_evidence: JsonValue = None
    calculation_trace: JsonValue = None
    failure: JsonValue = None
    official: dict[str, JsonValue] | None = None
    scientific_version: str
    implementation_version: str


class StructuredPreviewPage(BaseModel):
    preview: StructuredResultPreview
    start_window: int = Field(ge=0)
    total_windows: int = Field(gt=0)
    next_window: int | None = Field(default=None, gt=0)
