"""On-demand window fallback to completed full-Run chunked sidecar artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from app.algorithm_runtime.on_demand import DynamicWindowResult
from app.algorithm_runtime.on_demand_result_validation import validate_window_result
from app.persistence.repositories.run import RunRepository
from app.services.analysis.runs.artifacts import (
    ArtifactIntegrityError,
    ArtifactStore,
    WindowIndexUnavailable,
)
from app.algorithm_runtime.window_evidence import decode_window_evidence
from app.services.analysis.windows.dynamic_window_responses import session_cache_key


def try_materialize_from_completed_run(
    *,
    session: Any,
    plan: Any,
    identity: Any,
    capability: Any,
    database_path: Path,
    artifacts_root: Path,
    dynamic_artifact_store: Any,
    dynamic_repository: Any,
    window_record: Any,
) -> tuple[Any, DynamicWindowResult] | None:
    """Serve an on-demand window from a verified completed full-Run chunk."""
    validate_reuse = getattr(capability, "can_reuse_offline_window", None)
    if not callable(validate_reuse) or "window_output_kind" not in capability.manifest.output_schema:
        return None
    cache_key = session_cache_key(session)
    if not cache_key:
        return None
    run_repo = RunRepository(database_path)
    completed = run_repo.find_completed_cache(cache_key, session.project_id)
    if completed is None or completed.analysis_type != "official_algorithm":
        return None
    summary = completed.result_summary if isinstance(completed.result_summary, dict) else None
    structured = summary.get("structured") if isinstance(summary, dict) else None
    if not isinstance(structured, dict):
        return None
    windows = structured.get("windows")
    axes_meta = structured.get("axes")
    arrays_meta = structured.get("arrays")
    if not isinstance(windows, list) or not isinstance(axes_meta, dict) or not isinstance(arrays_meta, dict):
        return None

    target_index: int | None = None
    target_meta: dict[str, Any] | None = None
    for idx, item in enumerate(windows):
        if isinstance(item, dict) and item.get("start_sample") == plan.start_sample and item.get("end_sample") == plan.end_sample:
            target_index = idx
            target_meta = item
            break
    if target_index is None or target_meta is None:
        return None
    if target_meta.get("state") not in {"Complete", "Partial"} or target_meta.get("quality") in {"gate_failed", "unavailable"}:
        return None

    artifacts = run_repo.list_artifacts(completed.run_id)
    if not artifacts:
        return None
    store = ArtifactStore(run_repo, artifacts_root)
    try:
        row_arrays = store.read_window(artifacts[0], target_index)
        axis_arrays = store.read_window_axes(artifacts[0])
    except (OSError, ValueError, IndexError, ArtifactIntegrityError, WindowIndexUnavailable):
        return None

    try:
        axes: dict[str, Any] = {}
        axis_units: dict[str, str] = {}
        for name, meta in axes_meta.items():
            if not isinstance(meta, dict) or meta.get("array_key") not in axis_arrays:
                return None
            axes[name] = np.asarray(axis_arrays[meta["array_key"]], dtype=float)
            axis_units[name] = str(meta.get("unit", ""))

        data_arrays: dict[str, Any] = {}
        array_units: dict[str, str] = {}
        for name, meta in arrays_meta.items():
            if name.startswith("axis_") or name == "window_evidence_json" or name.startswith("__") or not isinstance(meta, dict):
                continue
            if name not in row_arrays:
                return None
            data_arrays[name] = np.asarray(row_arrays[name], dtype=float)
            array_units[name] = str(meta.get("unit", ""))

        evidence_list = (
            decode_window_evidence(
                row_arrays["window_evidence_json"], row_arrays.get("__window_evidence_psd"),
            )
            if "window_evidence_json" in row_arrays else []
        )
        evidence = evidence_list[0] if evidence_list else {}
        provenance = {
            **dict(target_meta.get("provenance") or {}),
            "scientific_cache_key": completed.cache_key,
            "served_from": "completed_full_run_chunk",
            "source_run_id": completed.run_id,
        }
        candidate = DynamicWindowResult(
            identity=identity,
            state="ready",
            output_kind=structured["output"]["kind"],
            axes=axes,
            axis_units=axis_units,
            arrays=data_arrays,
            array_units=array_units,
            quality=str(target_meta.get("quality", "clean")),
            evidence=evidence,
            provenance=provenance,
        )
        validated = validate_window_result(candidate, capability.manifest)
        config_dict = session.configuration if isinstance(session.configuration, dict) else {}
        if not validate_reuse(validated, sampling_rate_hz=float(identity.sfreq_hz if hasattr(identity, "sfreq_hz") else plan.sfreq_hz if hasattr(plan, "sfreq_hz") else session.configuration.get("_scientific_context", {}).get("sampling_rate_hz", 0)), config=config_dict):
            return None
        artifact_id = dynamic_artifact_store.write(window_record.window_id, validated)
        updated_window = None
        try:
            updated_window = dynamic_repository.publish_cached_window(
                window_record.window_id, artifact_id, quality=validated.quality,
            )
        finally:
            if updated_window is None:
                dynamic_artifact_store.remove_unreferenced(artifact_id)
        if updated_window is None:
            return None
        return updated_window, validated.model_dump(mode="json")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
