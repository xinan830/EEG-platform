"""Immutable dynamic window identity, transition invariants and capacity error shared with storage."""

from __future__ import annotations

from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator


class AlgorithmRuntimeError(Exception):
    code = "ALGORITHM_RUNTIME_ERROR"

    def __init__(self, message: str, *, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class DynamicWindowCapacityExceededError(AlgorithmRuntimeError):
    code = "WINDOW_CAPACITY_EXCEEDED"


OnDemandWindowState = Literal[
    "preparing_source",
    "queued",
    "computing_window",
    "ready",
    "insufficient_data",
    "rejected",
    "unavailable",
    "cancelled",
    "failed",
]


class DynamicSessionIdentity(BaseModel):
    """Immutable scientific identity shared by all windows in one session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    project_scope: str | None = None
    recording_id: str = Field(min_length=1)
    source_sha256: str = Field(min_length=1)
    algorithm_id: str = Field(min_length=1)
    definition_id: str = Field(min_length=1)
    definition_version: str = Field(min_length=1)
    # Empty only for experimental historical rows whose digest/build was not
    # recorded. New executions resolve both fields from the official runtime.
    definition_sha256: str = ""
    implementation_build: str = ""
    scientific_version: str = Field(min_length=1)
    implementation_identity: str = Field(min_length=1)
    configuration_sha256: str = Field(min_length=1)
    window_policy_version: str = Field(min_length=1)
    # Replay identity is separate from the target range: a stateful module
    # must never reuse a result prepared from a different reset/history.
    reset_origin_sample: StrictInt = Field(default=0, ge=0)
    context_identity: str = ""


class DynamicWindowIdentity(DynamicSessionIdentity):
    """Immutable scientific identity for one recording-relative window."""

    # A retry is a new execution generation for the same scientific range.  It
    # is part of the window identity so an old cancelled/failed execution can
    # remain immutable and auditable while a retry gets its own result record.
    generation: StrictInt = Field(default=0, ge=0)
    start_sample: StrictInt = Field(ge=0)
    end_sample: StrictInt = Field(gt=0)

    @model_validator(mode="after")
    def validate_range(self) -> "DynamicWindowIdentity":
        if self.end_sample <= self.start_sample:
            raise ValueError("dynamic window must use a positive half-open sample range")
        return self


TERMINAL_WINDOW_STATES: Final[frozenset[OnDemandWindowState]] = frozenset(
    {"ready", "insufficient_data", "rejected", "unavailable", "cancelled", "failed"}
)

_ALLOWED_TRANSITIONS: Final[dict[OnDemandWindowState, frozenset[OnDemandWindowState]]] = {
    "preparing_source": frozenset({"queued", "computing_window", "insufficient_data", "unavailable", "cancelled", "failed"}),
    "queued": frozenset({"preparing_source", "computing_window", "insufficient_data", "cancelled", "failed"}),
    # A lease recovery may safely requeue work that never published a result.
    "computing_window": frozenset({"queued", "ready", "rejected", "unavailable", "cancelled", "failed"}),
    "ready": frozenset(),
    "insufficient_data": frozenset(),
    "rejected": frozenset(),
    "unavailable": frozenset(),
    "cancelled": frozenset(),
    "failed": frozenset(),
}


def can_transition(current: OnDemandWindowState, target: OnDemandWindowState) -> bool:
    """Return whether a window may make one forward lifecycle transition."""

    return target in _ALLOWED_TRANSITIONS[current]


def require_transition(current: OnDemandWindowState, target: OnDemandWindowState) -> None:
    """Raise a stable error when a persistence update violates the lifecycle."""

    if not can_transition(current, target):
        raise ValueError(f"invalid dynamic window state transition: {current} -> {target}")
