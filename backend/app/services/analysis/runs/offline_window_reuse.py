"""Verified bridge from persisted on-demand windows to full offline Runs."""

from __future__ import annotations

from collections.abc import Callable
import json
from datetime import datetime, timedelta, timezone
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.algorithm_runtime.offline_execution import scientific_configuration_sha256
from app.core.provenance import sha256_json
from app.algorithm_runtime.on_demand import DynamicSessionIdentity, DynamicWindowIdentity, DynamicWindowResult
from app.algorithm_runtime.on_demand_result_validation import validate_window_result
from app.services.analysis.runs.artifacts import ArtifactStore
from app.persistence.repositories.dynamic_window import DynamicWindowRepository
from app.services.analysis.windows.dynamic_window_artifacts import DynamicWindowArtifactStore
from app.services.analysis.windows.full_window_batch_publish import (
    claim_full_windows_batch,
    commit_full_windows_batch,
    fail_claimed_full_windows,
    heartbeat_full_windows_batch,
)
from app.algorithm_runtime.window_evidence import decode_window_evidence


class OfflineWindowReuse:
    """Build a read-only provider for exact, verified dynamic windows."""

    def __init__(self, database_path: Path, artifacts_dir: Path):
        self.repository = DynamicWindowRepository(database_path)
        self.artifacts = DynamicWindowArtifactStore(Path(artifacts_dir) / "dynamic-windows", self.repository)

    @staticmethod
    def _session_identity(run: Any, resolved: dict[str, Any], module: Any, source_sha256: str) -> DynamicSessionIdentity:
        config = dict(resolved["config"])
        window_policy_version = getattr(module, "window_policy_version", "")
        replay_context = resolved["scientific_context"].get("replay_context", {})
        context_identity = str(replay_context.get("context_identity", ""))
        return DynamicSessionIdentity(
            project_scope=run.project_id, recording_id=run.recording_id, source_sha256=source_sha256,
            algorithm_id=module.manifest.algorithm_id, definition_id=resolved["definition_id"],
            definition_version=resolved["definition_version"], definition_sha256=resolved["definition_sha256"],
            implementation_build=run.implementation_version, scientific_version=resolved["scientific_version"],
            implementation_identity=module.manifest.implementation_identity,
            configuration_sha256=scientific_configuration_sha256(config, resolved["scientific_context"]),
            window_policy_version=window_policy_version,
            reset_origin_sample=int(replay_context.get("reset_origin_sample", 0)),
            context_identity=context_identity,
        )

    def provider(
        self,
        *,
        run: Any,
        resolved: dict[str, Any],
        registry: Any,
        source_sha256: str,
    ) -> Callable[[int, int], DynamicWindowResult | None] | None:
        if run.analysis_type != "official_algorithm":
            return None
        config = dict(resolved.get("config") or {})
        if config.get("mode") != "dynamic":
            return None
        module = registry.get(config["algorithm_id"], resolved["scientific_version"])
        validate_reuse = getattr(module, "can_reuse_offline_window", None)
        if not callable(validate_reuse) or "window_output_kind" not in module.manifest.output_schema:
            return None
        session_identity = self._session_identity(run, resolved, module, source_sha256)
        session = self.repository.ensure_session(
            session_identity,
            configuration={**config, "_scientific_context": resolved["scientific_context"]},
        )
        windows = {(item.start_sample, item.end_sample): item for item in self.repository.latest_windows(session.session_id)}
        miss_reasons: dict[str, int] = {}
        state_lock = threading.Lock()
        last_refresh = time.monotonic()

        def miss(reason: str) -> None:
            with state_lock:
                miss_reasons[reason] = miss_reasons.get(reason, 0) + 1

        def get_cached(
            start_sample: int,
            end_sample: int,
            *,
            check_cancelled: Callable[[], None] | None = None,
        ) -> DynamicWindowResult | None:
            nonlocal windows, last_refresh
            if check_cancelled is not None:
                check_cancelled()
            key = (start_sample, end_sample)
            with state_lock:
                row = windows.get(key)
                should_refresh = row is None and (time.monotonic() - last_refresh) >= 0.5
            if should_refresh:
                refreshed = {(item.start_sample, item.end_sample): item for item in self.repository.latest_windows(session.session_id)}
                with state_lock:
                    windows = refreshed
                    last_refresh = time.monotonic()
                    row = windows.get(key)
            if row is None:
                miss("not_cached")
                return None
            # When the combined strategy starts full analysis immediately
            # after the preview request, let the existing on-demand producer
            # finish this exact window before deciding to recompute it.  The
            # repository/lease state remains authoritative across restarts;
            # a bounded wait falls back to the normal validated full path.
            if row.state in {"queued", "preparing_source", "computing_window"}:
                # A full Run is another consumer while it waits for the
                # interactive producer. Without this protection subscription,
                # cancelling the UI subscription could cancel shared work that
                # the full Run is still waiting to reuse.
                protection = self.repository.create_subscription(
                    row.window_id,
                    f"full-reuse:{run.run_id}:{row.window_id}",
                    project_id=session.project_id,
                )
                try:
                    row = self.repository.wait_for_window_terminal(
                        row.window_id, timeout_s=3600.0, check_cancelled=check_cancelled,
                    )
                finally:
                    self.repository.cancel_subscription(
                        protection.subscription_id,
                        project_id=session.project_id,
                        cancel_unobserved_work=False,
                    )
                if row is None:
                    miss("window_disappeared")
                    return None
                with state_lock:
                    windows[key] = row
            if row.state != "ready" or not row.result_artifact_id:
                miss("not_reusable_state")
                return None
            try:
                manifest_sha256 = self.repository.artifact_manifest_digest(row.result_artifact_id)
                if not manifest_sha256:
                    miss("manifest_unverified")
                    return None
                payload = self.artifacts.read(
                    row.result_artifact_id,
                    manifest_sha256=manifest_sha256,
                )
                result = DynamicWindowResult.model_validate(payload)
                expected_identity = DynamicWindowIdentity(
                    project_scope=session.project_id,
                    recording_id=session.recording_id,
                    source_sha256=session.source_sha256,
                    algorithm_id=session.algorithm_id,
                    definition_id=session.definition_id,
                    definition_version=session.definition_version,
                    definition_sha256=session.definition_sha256,
                    implementation_build=session.implementation_build,
                    scientific_version=session.scientific_version,
                    implementation_identity=session.implementation_identity,
                    configuration_sha256=session.configuration_sha256,
                    window_policy_version=session.window_policy_version,
                    reset_origin_sample=session_identity.reset_origin_sample,
                    context_identity=session_identity.context_identity,
                    generation=row.generation,
                    start_sample=row.start_sample,
                    end_sample=row.end_sample,
                )
                if result.identity != expected_identity:
                    miss("identity_mismatch")
                    return None
                if result.provenance.get("scientific_cache_key") != run.cache_key:
                    miss("cache_key_mismatch")
                    return None
                validated = validate_window_result(result, module.manifest)
                if validated.state != "ready" or validated.quality != row.quality:
                    miss("state_quality_mismatch")
                    return None
                if not validate_reuse(
                    validated,
                    sampling_rate_hz=resolved["scientific_context"]["sampling_rate_hz"],
                    config=config,
                ):
                    miss("window_output_mismatch")
                    return None
                return validated
            except (OSError, ValueError, KeyError, TypeError):
                miss("artifact_invalid")
                return None

        get_cached.cache_miss_reasons = miss_reasons
        return get_cached

    def publish_full_windows(
        self,
        *,
        run: Any,
        resolved: dict[str, Any],
        registry: Any,
        source_sha256: str,
        result: dict[str, Any],
        arrays: dict[str, Any],
    ) -> int:
        """Publish full-run windows guarded by the durable full producer lease.

        The full algorithm remains the sole numerical producer. Publication is
        delayed until its validated result exists, then each window gets the
        same immutable artifact contract used by on-demand execution.
        """
        if run.analysis_type != "official_algorithm" or dict(resolved.get("config") or {}).get("mode") != "dynamic":
            return 0
        config = dict(resolved["config"])
        module = registry.get(config["algorithm_id"], resolved["scientific_version"])
        if (not callable(getattr(module, "can_reuse_offline_window", None)) or
                "window_output_kind" not in module.manifest.output_schema):
            return 0
        structured = result.get("structured") if isinstance(result, dict) else None
        if not isinstance(structured, dict) or not isinstance(structured.get("windows"), list):
            return 0
        window_items = [item for item in structured["windows"] if isinstance(item, dict)]
        if len(window_items) > ArtifactStore.MAX_WINDOWS_PER_CHUNK:
            # Large completed Runs already have digest-protected canonical chunks.
            # Keep on-demand artifacts for small Runs where they remain cheap.
            return 0
        identity = self._session_identity(run, resolved, module, source_sha256)
        # A full run may be the first producer for this scientific identity.
        # Create the shared session here so its published windows are visible
        # to later on-demand requests instead of requiring a prior preview.
        session = self.repository.ensure_session(
            identity,
            configuration={**config, "_scientific_context": resolved["scientific_context"]},
        )
        axis_values: dict[str, np.ndarray] = {}
        for name, metadata in (structured.get("axes") or {}).items():
            key = metadata.get("array_key") if isinstance(metadata, dict) else None
            if key not in arrays:
                return 0
            axis_values[name] = np.asarray(arrays[key], dtype=float)
        evidence_values: list[dict[str, Any]] = []
        raw_evidence = arrays.get("window_evidence_json")
        if raw_evidence is not None:
            try:
                evidence_values = decode_window_evidence(
                    raw_evidence, arrays.get("__window_evidence_psd"),
                )
            except (IndexError, TypeError, ValueError, json.JSONDecodeError):
                evidence_values = []
        worker_id = f"full-publisher-{run.run_id}"
        expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
        sfreq = float(resolved["scientific_context"]["sampling_rate_hz"])
        window_bounds = [
            (
                index,
                int(item["start_sample"]),
                int(item["end_sample"]),
                float(item.get("start_s", int(item["start_sample"]) / sfreq)),
                float(item.get("end_s", int(item["end_sample"]) / sfreq)),
            )
            for index, item in enumerate(window_items)
        ]
        claimed_windows = claim_full_windows_batch(
            self.repository,
            session_id=session.session_id,
            run_id=run.run_id,
            worker_id=worker_id,
            expiry_text=expiry,
            window_bounds=window_bounds,
        )
        if not claimed_windows:
            return 0

        publications = []
        written_artifacts: list[str] = []
        axis_units = {name: str((structured.get("axes") or {}).get(name, {}).get("unit", "")) for name in axis_values}
        array_units_map = {
            name: str((structured.get("arrays") or {}).get(name, {}).get("unit", ""))
            for name in arrays
            if not name.startswith("axis_") and name != "window_evidence_json" and not name.startswith("__")
        }
        output_kind = str(structured.get("output", {}).get("kind", "series"))
        identity_dict = identity.model_dump()
        last_heartbeat = time.monotonic()

        for pos, claimed in enumerate(claimed_windows):
            item = window_items[claimed.index]
            artifact_id: str | None = None
            try:
                if time.monotonic() - last_heartbeat >= 60:
                    pending = claimed_windows[pos:]
                    renewed_expiry = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
                    if heartbeat_full_windows_batch(
                        self.repository, worker_id=worker_id, leases=pending, expiry_text=renewed_expiry,
                    ) != len(pending):
                        raise RuntimeError("full-window publisher lost an active lease")
                    last_heartbeat = time.monotonic()
                dynamic_state = str(item.get("state") or "Complete")
                failure = item.get("failure")
                if isinstance(failure, dict) and "detail" in failure and "details" not in failure:
                    failure = {**failure, "details": failure.get("detail") or {}}
                    failure.pop("detail", None)
                if dynamic_state in {"Rejected", "Unavailable"}:
                    state = "rejected" if dynamic_state == "Rejected" else "unavailable"
                    quality = str(item.get("quality") or state)
                    payload_axes: dict[str, Any] = {}
                    payload_arrays: dict[str, Any] = {}
                else:
                    state, quality = "ready", str(item.get("quality") or "clean")
                    payload_axes = axis_values
                    payload_arrays = {}
                    for name, value in arrays.items():
                        if name.startswith("axis_") or name == "window_evidence_json" or name.startswith("__"):
                            continue
                        matrix = np.asarray(value)
                        if matrix.ndim == 0:
                            payload_arrays[name] = matrix
                        elif matrix.shape[0] == len(window_items):
                            payload_arrays[name] = matrix[claimed.index]
                        else:
                            payload_arrays[name] = matrix
                    if any(not np.isfinite(np.asarray(value, dtype=float)).all() for value in payload_arrays.values()):
                        state, quality = "unavailable", "unavailable"
                        payload_axes = {}
                        payload_arrays = {}
                        failure = {"code": "FULL_WINDOW_NONFINITE", "message": "完整结果窗口包含不可复用的非有限值"}
                evidence = dict(evidence_values[claimed.index]) if claimed.index < len(evidence_values) else {}
                provenance_id = sha256_json({"run_id": run.run_id, "window_id": claimed.window_id, "producer_mode": "full"})
                window_identity = DynamicWindowIdentity(
                    **identity_dict, generation=claimed.generation,
                    start_sample=claimed.start_sample, end_sample=claimed.end_sample,
                )
                dynamic_result = DynamicWindowResult(
                    identity=window_identity, state=state, output_kind=output_kind,
                    axes=payload_axes,
                    axis_units={name: axis_units[name] for name in payload_axes},
                    arrays=payload_arrays,
                    array_units={name: array_units_map[name] for name in payload_arrays},
                    quality=quality, failure=failure, evidence=evidence,
                    provenance={**dict(item.get("provenance") or {}),
                                "execution_mode": "full", "producer_mode": "full", "result_scope": "window",
                                "served_from": "full_computation", "scientific_cache_key": run.cache_key,
                                "provenance_id": provenance_id},
                )
                dynamic_result = validate_window_result(dynamic_result, module.manifest)
                # shortcut: derived windows can be rebuilt from the durable full-run artifact; use durable writes if they become authoritative.
                artifact_id = self.artifacts.write(
                    claimed.window_id, dynamic_result, durable_fsync=False, verify_readback=False,
                )
                written_artifacts.append(artifact_id)
                manifest_sha = self.artifacts.written_manifest_digest(artifact_id) if state == "ready" else None
                publications.append((claimed, state, quality, failure, artifact_id, manifest_sha))
            except Exception as exc:
                failure = {"code": "FULL_WINDOW_PUBLICATION_FAILED", "message": str(exc) or type(exc).__name__}
                try:
                    fail_claimed_full_windows(
                        self.repository,
                        worker_id=worker_id,
                        failed_item=claimed,
                        failure=failure,
                        remaining_items=claimed_windows[pos:],
                    )
                except (ValueError, KeyError):
                    pass
                for stale_artifact in written_artifacts:
                    self.artifacts.remove_unreferenced(stale_artifact)
                raise

        published = commit_full_windows_batch(self.repository, worker_id=worker_id, publications=publications)
        if published != len(publications):
            for stale_artifact in written_artifacts:
                self.artifacts.remove_unreferenced(stale_artifact)
            raise RuntimeError("full-window publisher lost a lease before batch commit")
        return published
