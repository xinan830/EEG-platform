"""Pure scientific contract for unified analysis execution snapshots.

Zero imports from app.core, app.models, or app.services are allowed here.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Literal

EXECUTION_SNAPSHOT_SCHEMA_VERSION = "execution-snapshot-v1"

SnapshotLevel = Literal["ok", "warning", "error"]
SnapshotPipelineKind = Literal[
    "standard_preprocessing",
    "solver_rereferenced",
    "independent_fixed_pipeline",
]
SnapshotPipelineMode = Literal[
    "raw_or_filter_only",
    "scientific_preprocessing",
    "fixed_model_preprocessing",
]
SnapshotScopeKind = Literal["window", "full_run", "interval"]


def _clean_float(value: float | None, *, ndigits: int = 6) -> float | None:
    if value is None:
        return None
    f = float(value)
    if not math.isfinite(f):
        return None
    return round(f, ndigits)


@dataclass(frozen=True)
class SnapshotDependencyScope:
    """Declares which viewer/preprocessing settings invalidate a snapshot."""

    depends_on_montage: bool = True
    depends_on_preprocessing: bool = True
    depends_on_bad_channels: bool = True
    depends_on_artifact_rejection: bool = True
    depends_on_artifact_removal: bool = True
    depends_on_filter: bool = False
    isolation_notice: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "depends_on_montage": bool(self.depends_on_montage),
            "depends_on_preprocessing": bool(self.depends_on_preprocessing),
            "depends_on_bad_channels": bool(self.depends_on_bad_channels),
            "depends_on_artifact_rejection": bool(self.depends_on_artifact_rejection),
            "depends_on_artifact_removal": bool(self.depends_on_artifact_removal),
            "depends_on_filter": bool(self.depends_on_filter),
            "isolation_notice": self.isolation_notice,
        }


def standard_preprocessing_scope(
    *, isolation_notice: str | None = None,
) -> SnapshotDependencyScope:
    """Standard scope: depends on montage, filter, bad channels, rejection, and removal."""
    return SnapshotDependencyScope(isolation_notice=isolation_notice)


def stft_scope() -> SnapshotDependencyScope:
    """STFT applies bad-channel and bad-segment policies, but not ICA/SSP/EOG removal."""
    return SnapshotDependencyScope(
        depends_on_montage=True,
        depends_on_preprocessing=True,
        depends_on_bad_channels=True,
        depends_on_artifact_rejection=True,
        depends_on_artifact_removal=False,
        depends_on_filter=False,
        isolation_notice="STFT 时频图仅应用坏导与坏段策略，不应用 ICA、SSP 或 EOG 去伪迹。",
    )


def solver_rereferenced_scope(
    *, solver_reference_label: str = "19 导平均参考投影 (CAR)",
) -> SnapshotDependencyScope:
    """3D source localization re-references retained cortical leads internally."""
    return SnapshotDependencyScope(
        depends_on_montage=True,
        depends_on_preprocessing=True,
        depends_on_bad_channels=True,
        depends_on_artifact_rejection=True,
        depends_on_artifact_removal=True,
        depends_on_filter=False,
        isolation_notice=f"求解器内部对保留皮层通道施加「{solver_reference_label}」，并对正向模型同步投影。",
    )


def independent_fixed_scope(isolation_notice: str) -> SnapshotDependencyScope:
    """Independent model pipeline isolated from viewer montage/filter/preprocessing."""
    return SnapshotDependencyScope(
        depends_on_montage=False,
        depends_on_preprocessing=False,
        depends_on_bad_channels=False,
        depends_on_artifact_rejection=False,
        depends_on_artifact_removal=False,
        depends_on_filter=False,
        isolation_notice=isolation_notice,
    )


@dataclass(frozen=True)
class SnapshotDataInput:
    """Actual channel, reference, sampling-rate, and unit inputs."""

    original_channel_count: int | None
    effective_channel_count: int
    effective_channels: tuple[str, ...]
    excluded_channels: tuple[str, ...]
    selected_montage_id: str | None
    selected_reference: str
    effective_reference: str
    original_sfreq_hz: float | None
    effective_sfreq_hz: float | None
    input_unit: str
    input_status: SnapshotLevel = "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_channel_count": self.original_channel_count,
            "effective_channel_count": int(self.effective_channel_count),
            "effective_channels": list(self.effective_channels),
            "excluded_channels": list(self.excluded_channels),
            "selected_montage_id": self.selected_montage_id,
            "selected_reference": self.selected_reference,
            "effective_reference": self.effective_reference,
            "original_sfreq_hz": _clean_float(self.original_sfreq_hz),
            "effective_sfreq_hz": _clean_float(self.effective_sfreq_hz),
            "input_unit": self.input_unit,
            "input_status": self.input_status,
        }


@dataclass(frozen=True)
class SnapshotTimeWindow:
    """Requested vs actual time bounds and valid-data coverage."""

    requested_start_s: float | None
    requested_end_s: float | None
    effective_start_s: float | None
    effective_end_s: float | None
    duration_s: float | None
    effective_clean_duration_s: float | None
    rejected_artifact_duration_s: float | None
    valid_coverage_ratio: float | None
    effective_sample_count: int | None
    scope_kind: SnapshotScopeKind = "window"

    def to_dict(self) -> dict[str, Any]:
        return {
            "requested_start_s": _clean_float(self.requested_start_s),
            "requested_end_s": _clean_float(self.requested_end_s),
            "effective_start_s": _clean_float(self.effective_start_s),
            "effective_end_s": _clean_float(self.effective_end_s),
            "duration_s": _clean_float(self.duration_s),
            "effective_clean_duration_s": _clean_float(self.effective_clean_duration_s),
            "rejected_artifact_duration_s": _clean_float(self.rejected_artifact_duration_s),
            "valid_coverage_ratio": _clean_float(self.valid_coverage_ratio),
            "effective_sample_count": self.effective_sample_count,
            "scope_kind": self.scope_kind,
        }


@dataclass(frozen=True)
class SnapshotSignalProcessing:
    """Exact preprocessing status, executed steps, and parameters."""

    preprocessing_enabled: bool
    pipeline_mode: SnapshotPipelineMode
    applied_steps: tuple[str, ...]
    filter_low_hz: float | None
    filter_high_hz: float | None
    notch_hz: float | None
    filter_phase: str | None
    bad_channel_policy: str
    bad_channels: tuple[str, ...]
    artifact_rejection_policy: str
    artifact_rejected_duration_s: float | None
    artifact_segment_count: int | None
    artifact_removal_method: str
    artifact_removal_applied: bool
    artifact_removal_reason: str | None
    ica_excluded_components: tuple[int, ...]
    ica_confirmed: bool | None
    ica_fit_fingerprint: str | None
    preprocessing_identity: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "preprocessing_enabled": bool(self.preprocessing_enabled),
            "pipeline_mode": self.pipeline_mode,
            "applied_steps": list(self.applied_steps),
            "filter_low_hz": _clean_float(self.filter_low_hz),
            "filter_high_hz": _clean_float(self.filter_high_hz),
            "notch_hz": _clean_float(self.notch_hz),
            "filter_phase": self.filter_phase,
            "bad_channel_policy": self.bad_channel_policy,
            "bad_channels": list(self.bad_channels),
            "artifact_rejection_policy": self.artifact_rejection_policy,
            "artifact_rejected_duration_s": _clean_float(self.artifact_rejected_duration_s),
            "artifact_segment_count": self.artifact_segment_count,
            "artifact_removal_method": self.artifact_removal_method,
            "artifact_removal_applied": bool(self.artifact_removal_applied),
            "artifact_removal_reason": self.artifact_removal_reason,
            "ica_excluded_components": [int(i) for i in self.ica_excluded_components],
            "ica_confirmed": self.ica_confirmed,
            "ica_fit_fingerprint": self.ica_fit_fingerprint,
            "preprocessing_identity": self.preprocessing_identity,
        }


@dataclass(frozen=True)
class SnapshotParamItem:
    """One algorithm-specific parameter row."""

    key: str
    label: str
    value: str

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "value": self.value}


@dataclass(frozen=True)
class SnapshotCheckItem:
    """One self-check or quality warning item."""

    code: str
    level: SnapshotLevel
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "level": self.level, "message": self.message}


@dataclass(frozen=True)
class SnapshotReproducibility:
    """De-identified reproducibility identifiers (never filesystem paths)."""

    recording_key: str
    source_sha256: str | None
    input_digest: str | None
    generated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "recording_key": self.recording_key,
            "source_sha256": self.source_sha256,
            "input_digest": self.input_digest,
            "generated_at": self.generated_at,
        }


@dataclass(frozen=True)
class AnalysisExecutionSnapshot:
    """Unified backend-authored execution snapshot for any EEG analysis."""

    schema_version: str
    overall_status: SnapshotLevel
    algorithm_id: str
    algorithm_label: str
    algorithm_version: str
    pipeline_kind: SnapshotPipelineKind
    dependency_scope: SnapshotDependencyScope
    data_input: SnapshotDataInput
    time_window: SnapshotTimeWindow
    signal_processing: SnapshotSignalProcessing
    algorithm_params: tuple[SnapshotParamItem, ...]
    quality_checks: tuple[SnapshotCheckItem, ...]
    reproducibility: SnapshotReproducibility

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "overall_status": self.overall_status,
            "algorithm_id": self.algorithm_id,
            "algorithm_label": self.algorithm_label,
            "algorithm_version": self.algorithm_version,
            "pipeline_kind": self.pipeline_kind,
            "dependency_scope": self.dependency_scope.to_dict(),
            "data_input": self.data_input.to_dict(),
            "time_window": self.time_window.to_dict(),
            "signal_processing": self.signal_processing.to_dict(),
            "algorithm_params": [item.to_dict() for item in self.algorithm_params],
            "quality_checks": [item.to_dict() for item in self.quality_checks],
            "reproducibility": self.reproducibility.to_dict(),
        }
