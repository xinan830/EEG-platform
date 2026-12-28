"""Traceable synchronous execution facade for existing backend analyses."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4


from app.core.config import ARTIFACTS_DIR, DATABASE_PATH
from app.scientific.contracts.preprocessing_identity import with_offline_preprocessing
from app.core.provenance import (
    execution_environment,
    implementation_version,
    sha256_json,
)
from app.algorithm_runtime.offline_execution import (
    official_definition_sha256,
    scientific_cache_key,
    scientific_cache_configuration_sha256,
    scientific_configuration_sha256,
    scientific_context_snapshot,
)
from app.algorithm_runtime.errors import InvalidAlgorithmResultError, RetiredAlgorithmVersionError
from app.algorithm_runtime.contracts import (
    DYNAMIC_ANALYSIS_RESULT_CONTRACT_VERSION,
    OFFICIAL_ALGORITHM_RESULT_CONTRACT_VERSION,
)
from app.algorithm_runtime.registry import AlgorithmRegistry
from app.scientific.contracts.analysis import ANALYSIS_ALGORITHM_VERSION
from app.scientific.quality import SpectralQualityGateError
from app.scientific.contracts.types import SampleRange
from app.services.analysis.official_algorithm_catalog import ensure_official_definitions, official_definition_identity
from app.services.analysis.runs.run_request_inputs import resolve_official_montage_snapshot, resolve_spectral_run_request
from app.models.official_algorithm_run import OfficialAlgorithmRunConfig
from app.models.run import AnalysisRun, RunCreateRequest, RunStatus, StructuredRunError
from app.services.analysis.runs.artifacts import ArtifactStore
from app.services.workspace.definitions import DefinitionService
from app.services.recordings.recordings import RecordingService
from app.services.analysis.runs.run_analysis_executor import RunAnalysisExecutor
from app.services.analysis.spectral_analysis import SpectralAnalysisService
from app.persistence.clock import utc_now
from app.persistence.repositories.run import RunRepository
from app.algorithm_runtime.availability import require_active_algorithm_id


class RunConflictError(RuntimeError):
    pass


class RunService:
    def __init__(
        self,
        recordings: RecordingService,
        database_path: Path = DATABASE_PATH,
        artifacts_dir: Path = ARTIFACTS_DIR,
        *,
        algorithm_registry: AlgorithmRegistry,
        spectral_analysis: SpectralAnalysisService | None = None,
    ):
        self.recordings = recordings
        self.repository = RunRepository(database_path)
        self.artifacts = ArtifactStore(self.repository, artifacts_dir)
        self.definition_service = DefinitionService(database_path)
        ensure_official_definitions(self.definition_service)
        self.algorithm_runtime_registry = algorithm_registry
        from app.services.analysis.windows.stateful_replay import StatefulReplayStore
        self.executor = RunAnalysisExecutor(
            recordings,
            self.algorithm_runtime_registry,
            spectral_analysis=spectral_analysis,
            stateful_replay_store=StatefulReplayStore(Path(artifacts_dir) / "dynamic-windows"),
        )
        self.spectral_analysis = self.executor.spectral_analysis
        self.offline_scientific_preprocessing = self.spectral_analysis.offline_preprocessing

    def create(self, request: RunCreateRequest) -> AnalysisRun:
        if request.execution_mode != "full":
            raise ValueError("按需分析必须通过动态窗口接口执行，不能创建全量 Run")
        recording = self.recordings.require_recording(request.recording_id)
        if not recording.source_sha256:
            raise ValueError("recording source identity is unavailable")
        recording = self._recording_for_request(request, recording)
        resolved = self._resolve_request(request, recording)
        # ``display_state`` belongs to the renderer/session, not the scientific Run.
        config_sha256 = sha256_json(resolved["config"])
        scientific_config_sha256 = scientific_cache_configuration_sha256(
            resolved["config"], resolved["scientific_context"],
        )
        build = implementation_version()
        cache_key = scientific_cache_key(
            source_sha256=recording.source_sha256,
            definition_sha256=resolved["definition_sha256"],
            config_sha256=scientific_config_sha256,
            implementation_build=build,
            actual_range=resolved["actual_range"],
        )
        now = utc_now()
        run = AnalysisRun(
            run_id=uuid4().hex,
            recording_id=recording.id,
            analysis_type=request.analysis_type,
            status=RunStatus.QUEUED,
            definition_id=resolved["definition_id"],
            definition_version=resolved["definition_version"],
            scientific_version=resolved["scientific_version"],
            implementation_version=build,
            config=resolved["config"],
            config_sha256=config_sha256,
            cache_key=cache_key,
            requested_range=resolved["requested_range"],
            actual_range=None,
            channel_mapping=resolved["channel_mapping"],
            reference=resolved["reference"],
            filters=resolved["filters"],
            window=resolved["window"],
            quality_rules=resolved["quality_rules"],
            environment=execution_environment(),
            is_preview=request.preview,
            execution_mode="full",
            created_at=now,
            updated_at=now,
        )
        self.repository.create(run)
        self.repository.update_status(run.run_id, RunStatus.RUNNING)

        cached = self.repository.find_completed_cache(cache_key)
        if cached is not None and cached.run_id != run.run_id:
            artifact_source_run_id = self.resolve_artifact_source_run_id(cached.run_id)
            return self.repository.update_status(
                run.run_id,
                RunStatus.COMPLETED,
                actual_range=cached.actual_range,
                result_summary=cached.result_summary,
                reused_from_run_id=artifact_source_run_id,
            )

        try:
            result, arrays, unit = self.executor.execute(request.analysis_type, recording, resolved)
            structured = result.get("structured") if isinstance(result, dict) else None
            window_ranges = structured.get("windows") if isinstance(structured, dict) else None
            metric = result.get("metric") if isinstance(result, dict) else None
            if isinstance(metric, dict) and metric.get("mode") == "dynamic":
                window_ranges = []
                for point in metric["series"]:
                    samples = SampleRange.from_seconds(point["window_start_s"],
                                                       point["window_end_s"], recording.sfreq)
                    window_ranges.append({"start_sample": samples.start_sample,
                                          "end_sample": samples.end_sample,
                                          "start_s": point["window_start_s"],
                                          "end_s": point["window_end_s"]})
            artifact = self.artifacts.write_npz(
                run.run_id, request.analysis_type, arrays, unit,
                window_ranges=window_ranges if isinstance(window_ranges, list) else None,
            )
            summary = {**result, "artifacts": [artifact.model_dump(mode="json")]}
            return self.repository.update_status(
                run.run_id,
                RunStatus.COMPLETED,
                actual_range=resolved["actual_range"],
                result_summary=summary,
            )
        except ValueError as exc:
            is_gate = isinstance(exc, SpectralQualityGateError)
            status = RunStatus.GATE_FAILED if is_gate else RunStatus.FAILED
            quality = exc.quality if isinstance(exc, SpectralQualityGateError) else None
            return self.repository.update_status(
                run.run_id,
                status,
                actual_range=resolved["actual_range"],
                result_summary={
                    "psd": None,
                    "band_power": None,
                    "relative_band_power": None,
                    "quality": quality,
                } if is_gate else None,
                error=StructuredRunError(
                    code=exc.code if isinstance(exc, InvalidAlgorithmResultError) else "QUALITY_GATE_FAILED" if is_gate else "ANALYSIS_INPUT_INVALID",
                    message=str(exc),
                    stage="analysis",
                    details={"quality": quality} if quality is not None else {},
                ),
            )
        except Exception as exc:
            return self.repository.update_status(
                run.run_id,
                RunStatus.FAILED,
                actual_range=resolved["actual_range"],
                error=StructuredRunError(
                    code="ANALYSIS_EXECUTION_FAILED",
                    message=str(exc) or f"分析执行抛出 {type(exc).__name__}",
                    stage="analysis",
                    details={"exception_type": type(exc).__name__, "exception_message": str(exc)},
                ),
            )

    def get(self, run_id: str) -> AnalysisRun:
        run = self.repository.get(run_id)
        if run is None:
            raise KeyError("run not found")
        return run

    def list(self, recording_id: str | None = None, limit: int = 100) -> list[AnalysisRun]:
        return self.repository.list(recording_id, limit)

    def cancel(self, run_id: str) -> AnalysisRun:
        run = self.get(run_id)
        if run.status is not RunStatus.QUEUED:
            raise RunConflictError(f"run in {run.status.value} state cannot be cancelled")
        return self.repository.update_status(run_id, RunStatus.CANCELLED)

    def list_artifacts(self, run_id: str):
        return self.repository.list_artifacts(self.resolve_artifact_source_run_id(run_id))

    def _recording_for_request(self, request: RunCreateRequest, recording: Any) -> Any:
        """Bind the immutable recording to the selected analysis montage snapshot."""
        if request.analysis_type != "official_algorithm":
            return recording
        require_active_algorithm_id(request.config.get("algorithm_id"))
        config = OfficialAlgorithmRunConfig.model_validate(request.config)
        if not config.analysis_montage_id:
            return recording
        return self.recordings.select_analysis_montage(recording, config.analysis_montage_id)

    def resolve_artifact_source_run_id(self, run_id: str) -> str:
        """Follow cache reuse provenance to the Run that owns the artifact."""
        visited: set[str] = set()
        current_id = run_id
        while True:
            if current_id in visited:
                raise ValueError("Run cache reuse chain contains a cycle")
            visited.add(current_id)
            current = self.get(current_id)
            if not current.reused_from_run_id:
                return current.run_id
            current_id = current.reused_from_run_id

    def _resolve_official_algorithm_request(self, request: RunCreateRequest, recording: Any) -> dict[str, Any]:
        require_active_algorithm_id(request.config.get("algorithm_id"))
        official_config = OfficialAlgorithmRunConfig.model_validate(request.config)
        montage_snapshot = official_config.montage_snapshot()
        module = self.algorithm_runtime_registry.get_current(official_config.algorithm_id)
        if official_config.preprocessing is not None:
            official_config.preprocessing.validate_capabilities(module.manifest.signal_requirements)
        if (official_config.scientific_version is not None
                and official_config.scientific_version != module.manifest.scientific_version):
            raise RetiredAlgorithmVersionError(
                f"official algorithm version {official_config.scientific_version!r} is retired",
                detail={"algorithm_id": official_config.algorithm_id,
                        "requested_version": official_config.scientific_version,
                        "current_version": module.manifest.scientific_version},
            )
        duration = float(recording.duration_s or 0.0)
        if official_config.time.end_s > duration + 1.5 / float(recording.sfreq or 1.0):
            raise ValueError(f"official analysis range exceeds recording duration of {duration:.3f} s")
        from app.services.recordings.recording_channel_roles import (
            scientific_channel_names,
            validate_imported_raw_analysis_channels,
        )
        available_channels = {str(item).casefold() for item in scientific_channel_names(self.recordings, recording)}
        assert self.executor.algorithm_runtime is not None
        typed_runtime_config = self.executor.algorithm_runtime.validate_config(
            module=module, config=official_config.runtime_config(),
        )
        channels = module.requested_channels(typed_runtime_config)
        unknown = [item for item in channels if item.casefold() not in available_channels]
        if unknown:
            raise ValueError(f"official analysis channel does not exist: {unknown[0]}")
        validate_imported_raw_analysis_channels(recording, channels)
        enriched_montage = (
            resolve_official_montage_snapshot(recording, montage_snapshot, channels)
            if montage_snapshot is not None else None
        )
        manifest = module.manifest
        config = official_config.model_copy(update={"scientific_version": manifest.scientific_version}).model_dump(mode="json")
        requested_range = official_config.time.model_dump(mode="json")
        run_definition_id, run_definition_version, definition_digest = official_definition_identity(
            self.definition_service, manifest.algorithm_id,
        )
        definition = {
            "kind": "official_algorithm",
            "definition_id": run_definition_id,
            "definition_version": run_definition_version,
            "definition_digest": definition_digest,
            "algorithm_id": manifest.algorithm_id,
            "scientific_version": manifest.scientific_version,
            "implementation_identity": manifest.implementation_identity,
        }
        execution_snapshot = module.execution_snapshot(typed_runtime_config)
        return {
            "config": config,
            "channels": channels,
            "requested_range": requested_range,
            "actual_range": dict(requested_range),
            "run_definition_id": run_definition_id,
            "run_definition_version": run_definition_version,
            "definition": definition,
            "scientific_version": manifest.scientific_version,
            "window": execution_snapshot.window,
            "window_policy_version": getattr(module, "window_policy_version", ""),
            "filters": execution_snapshot.filters,
            "quality_rules": execution_snapshot.quality_rules,
            "enriched_montage": enriched_montage,
        }

    def _build_resolved_run_payload(self, request: RunCreateRequest, recording: Any, resolved: dict[str, Any]) -> dict[str, Any]:
        config = resolved["config"]
        definition = resolved["definition"]
        filters = with_offline_preprocessing(resolved["filters"], config)
        signal_source = self.recordings.analysis_signal_provenance(recording)
        if signal_source["signal_mode"] == "acquisition_montage":
            definition = {**definition, "signal_source": signal_source}
        channel_mapping: dict[str, Any] = {"channels": resolved["channels"], "signal_source": signal_source}
        reference: dict[str, Any] = {"mode": signal_source["analysis_reference"]}
        if resolved["enriched_montage"] is not None:
            channel_mapping["analysis_montage"] = resolved["enriched_montage"]
            reference["analysis_montage"] = resolved["enriched_montage"]
        scientific_context = scientific_context_snapshot(
            sampling_rate_hz=float(recording.sfreq or 0.0),
            signal_mapping=channel_mapping,
            reference=reference,
            filters=filters,
            quality_rules=resolved["quality_rules"],
            window=resolved["window"],
            window_policy_version=resolved.get("window_policy_version", ""),
            reset_origin_sample=(int(config["time"]["start_s"] * float(recording.sfreq))
                                 if resolved["window"].get("cross_window_state") else 0),
        )
        # The metric's numerical definition is immutable, while its persisted
        # evidence contract is independently versioned so legacy summaries
        # without debug evidence cannot be reused as current Run results.
        if request.analysis_type == "official_algorithm":
            definition_sha = official_definition_sha256(
                definition_id=definition["definition_id"],
                definition_version=definition["definition_version"],
                definition_digest=definition["definition_digest"],
                algorithm_id=definition["algorithm_id"],
                scientific_version=definition["scientific_version"],
                implementation_identity=definition["implementation_identity"],
                result_contract_version=(
                    DYNAMIC_ANALYSIS_RESULT_CONTRACT_VERSION
                    if config.get("mode") == "dynamic"
                    else OFFICIAL_ALGORITHM_RESULT_CONTRACT_VERSION
                ),
            )
        else:
            definition_sha = sha256_json(definition)
        return {
            "config": config,
            "definition_id": resolved["run_definition_id"],
            "definition_version": resolved["run_definition_version"],
            "requested_range": resolved["requested_range"],
            "actual_range": resolved["actual_range"],
            "channel_mapping": channel_mapping,
            "reference": reference,
            "filters": filters,
            "window": resolved["window"],
            "quality_rules": resolved["quality_rules"],
            "scientific_context": scientific_context,
            "definition_sha256": definition_sha,
            "scientific_version": resolved["scientific_version"],
        }

    def _resolve_request(self, request: RunCreateRequest, recording: Any) -> dict[str, Any]:
        resolved = (
            self._resolve_official_algorithm_request(request, recording)
            if request.analysis_type == "official_algorithm"
            else resolve_spectral_run_request(self.recordings, request, recording)
        )
        return self._build_resolved_run_payload(request, recording, resolved)
