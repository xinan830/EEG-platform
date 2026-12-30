"""Build additive, backend-authored evidence views for persisted analysis runs."""

from __future__ import annotations

from typing import Any

from app.models.run import AnalysisRun
from app.core.execution_snapshot_builder import build_run_execution_snapshot
from app.core.execution_snapshot_extractors import normalize_reference_label
from app.core.effective_evidence import build_effective_evidence_v1
from app.algorithm_runtime.registry import AlgorithmRegistry
from app.algorithm_runtime.offline_execution import OFFLINE_EXECUTION_CONTRACT_VERSION
from app.algorithm_runtime.availability import (
    RETIRED_ALGORITHM_ERROR_CODE,
    retired_algorithm_error,
    retired_algorithm_id,
)


CONTRACT_VERSION = "analysis-provenance-v1"


def _as_dict(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, dict) else {}


def _metric_context(run: AnalysisRun) -> tuple[dict[str, Any], dict[str, Any]]:
    summary = _as_dict(run.result_summary)
    metric = _as_dict(summary.get("metric") or summary.get("structured"))
    if metric.get("mode") != "dynamic":
        return metric, metric
    series = metric.get("series")
    if not isinstance(series, list) or not series:
        return metric, metric
    latest = next((item for item in reversed(series) if isinstance(item, dict)), {})
    return metric, _as_dict(latest)


def _range(value: object) -> dict[str, float] | None:
    payload = _as_dict(value)
    try:
        return {"start_s": float(payload["start_s"]), "end_s": float(payload["end_s"])}
    except (KeyError, TypeError, ValueError):
        return None


def _welch(evidence: dict[str, Any]) -> dict[str, object] | None:
    contract = _as_dict(evidence.get("welch_contract"))
    try:
        return {
            "segment_s": float(contract["welch_segment_s"]),
            "window": str(contract["welch_window"]),
            "overlap_fraction": float(contract["welch_segment_overlap"]),
            "step_s": float(contract["welch_step_s"]),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _frequency(evidence: dict[str, Any]) -> dict[str, object] | None:
    values = evidence.get("frequencies_hz")
    if not isinstance(values, list) or not values:
        return None
    try:
        frequencies = [float(value) for value in values]
    except (TypeError, ValueError):
        return None
    return {"low_hz": frequencies[0], "high_hz": frequencies[-1], "point_count": len(frequencies)}



def _extensions(metric: dict[str, Any], point: dict[str, Any], evidence: dict[str, Any]) -> list[dict[str, object]]:
    extensions: list[dict[str, object]] = []
    band_power = evidence.get("band_power")
    relative = evidence.get("relative_band_power")
    if isinstance(band_power, dict) and isinstance(relative, dict):
        extensions.append({
            "kind": "spectral_band_power",
            "data": {"band_power": band_power, "relative_band_power": relative, "unit": "uV^2"},
        })

    inputs = point.get("inputs", metric.get("inputs"))
    output = _as_dict(point.get("output"))
    if isinstance(inputs, dict) and output:
        extensions.append({"kind": "metric_inputs_output", "data": {"inputs": inputs, "output": output}})
    trace = point.get("calculation_trace", metric.get("calculation_trace"))
    if isinstance(trace, dict) and isinstance(trace.get("inputs"), list):
        extensions.append({"kind": "algorithm_calculation", "data": trace})
    return extensions


def build_analysis_provenance(
    run: AnalysisRun,
    *,
    algorithm_registry: AlgorithmRegistry | None = None,
) -> dict[str, object]:
    """Project current persisted evidence without calculating scientific values."""
    from app.services.analysis.results.current_algorithm_result import require_current_result

    require_current_result(run)
    summary = _as_dict(run.result_summary)
    metric, point = _metric_context(run)
    evidence = _as_dict(point.get("spectral_evidence") or metric.get("spectral_evidence") or summary)
    official = _as_dict(point.get("official") or metric.get("official"))
    projection = {}
    if run.analysis_type == "official_algorithm":
        if algorithm_registry is None:
            raise ValueError("algorithm_registry is required for official_algorithm provenance")
        module = algorithm_registry.get_current(run.config["algorithm_id"])
        projector = getattr(module, "project_provenance", None)
        if callable(projector):
            projection = projector(official)
    evidence = {**evidence, **_as_dict(projection.get("evidence"))}
    mode = str(metric.get("mode") or run.config.get("mode") or "static")
    actual_range = _range({"start_s": point.get("window_start_s"), "end_s": point.get("window_end_s")})
    actual_range = actual_range or _range(metric.get("actual_range")) or _range(run.actual_range)
    quality = point.get("source_quality") or metric.get("source_quality") or evidence.get("quality")
    quality_payload = _as_dict(quality) or None
    sample_coordinate = _as_dict(official.get("sample_coordinate")) or None
    channel = point.get("channel") or metric.get("channel") or run.config.get("channel")
    signal_source = _as_dict((run.channel_mapping or {}).get("signal_source"))
    source_sha256 = str(signal_source.get("source_sha256") or "") or None

    module_fields = _as_dict(projection.get("fields"))
    official_identity = None
    if run.analysis_type == "official_algorithm":
        official_identity = {
            "algorithm_id": run.config.get("algorithm_id"),
            "definition_id": run.definition_id,
            "definition_version": run.definition_version,
            "scientific_version": run.scientific_version,
            "implementation_identity": summary.get("implementation_identity", run.config.get("implementation_identity")),
            "implementation_build": run.implementation_version,
        }
    req_range = _range(run.requested_range) or {"start_s": 0.0, "end_s": 0.0}
    eff_range = actual_range or req_range
    freq_info = module_fields.get("frequency") or _frequency(evidence) or {}
    # A display label may be a pair ("F3/F4") or only the primary role.
    # The recorded ordered inputs are authoritative, even if a name contains "/".
    ordered = metric.get("channel_order") or (run.channel_mapping or {}).get("channels") or summary.get("channel_order")
    if isinstance(ordered, (list, tuple)) and ordered:
        eff_channels = [str(item) for item in ordered]
    else:
        eff_channels = [str(channel)] if channel is not None else []
    original_rate = (sample_coordinate or {}).get("sfreq_hz")
    effective_rate = evidence.get("sfreq_hz") or original_rate
    effective_ev = build_effective_evidence_v1(
        recording_id=str(run.recording_id),
        source_sha256=source_sha256,
        algorithm_id=str(run.config.get("algorithm_id") or run.analysis_type),
        algorithm_version=str(run.scientific_version or ""),
        requested_start_s=float(req_range["start_s"]),
        requested_end_s=float(req_range["end_s"]),
        effective_start_s=float(eff_range["start_s"]),
        effective_end_s=float(eff_range["end_s"]),
        original_sfreq_hz=float(original_rate or effective_rate or 0.0),
        effective_sfreq_hz=float(effective_rate or 0.0),
        effective_channels=eff_channels,
        effective_clean_duration_s=evidence.get("effective_clean_duration_s") if mode == "static" else None,
        selected_reference=normalize_reference_label(evidence.get("analysis_reference", run.reference))[0],
        effective_reference=normalize_reference_label(evidence.get("analysis_reference", run.reference))[0],
        preprocessing_identity=str(run.cache_key or run.config_sha256 or ""),
        low_hz=float(freq_info["low_hz"]) if "low_hz" in freq_info else None,
        high_hz=float(freq_info["high_hz"]) if "high_hz" in freq_info else None,
        quality_status=str(run.status.value),
    )
    welch_info = _welch(evidence)
    execution_snapshot = build_run_execution_snapshot(
        run,
        effective_evidence=effective_ev,
        welch=welch_info,
        frequency=freq_info,
    )
    return {
        "contract_version": CONTRACT_VERSION,
        "status": run.status.value,
        "analysis_type": run.analysis_type,
        "definition_version": run.definition_version,
        "official_algorithm_identity": official_identity,
        "scientific_algorithm_version": run.scientific_version,
        "implementation_version": run.implementation_version,
        "config_sha256": run.config_sha256,
        "execution_contract_version": OFFLINE_EXECUTION_CONTRACT_VERSION,
        "execution_mode": run.execution_mode,
        "execution_provenance": _as_dict(summary.get("execution_provenance")) or None,
        "scientific_cache_key": run.cache_key,
        "mode": mode,
        "requested_range": _range(run.requested_range),
        "actual_range": actual_range,
        "sample_coordinate": sample_coordinate,
        "channel": str(channel) if channel is not None else None,
        "channel_mapping": run.channel_mapping,
        "analysis_reference": evidence.get("analysis_reference", run.reference),
        "sfreq_hz": effective_rate,
        "filter": evidence.get("filter_contract", run.filters) or None,
        "preprocessing": module_fields.get("preprocessing"),
        "method": module_fields.get("method"),
        "welch": welch_info,
        "frequency": module_fields.get("frequency") or _frequency(evidence),
        "quality_label_zh": module_fields.get("quality_label_zh"),
        "quality": quality_payload,
        "effective_evidence": effective_ev,
        "input_digest": effective_ev["input_digest"],
        "execution_snapshot": execution_snapshot,
        "extensions": [*_extensions(metric, point, evidence), *projection.get("extensions", [])],
    }


def build_window_preview_snapshot(
    run: AnalysisRun,
    selection: Any,
    response: dict[str, object],
    *,
    algorithm_registry: AlgorithmRegistry | None = None,
) -> dict[str, object]:
    """Build execution-snapshot-v1 for a single window-preview response."""
    prov = build_analysis_provenance(run, algorithm_registry=algorithm_registry)
    eff_ev = prov.get("effective_evidence") if isinstance(prov.get("effective_evidence"), dict) else {}
    win = selection.window
    return build_run_execution_snapshot(
        run,
        effective_evidence=eff_ev,
        welch=prov.get("welch") if isinstance(prov.get("welch"), dict) else None,
        frequency=prov.get("frequency") if isinstance(prov.get("frequency"), dict) else None,
        window_context={
            "window_start_s": response.get("window_start_s"),
            "window_end_s": response.get("window_end_s"),
            "quality_status": win.quality_status if win is not None else selection.status,
            "reason_codes": list(win.reason_codes) if win is not None else list(selection.reason_codes),
        },
    )


def serialize_analysis_run(
    run: AnalysisRun,
    *,
    algorithm_registry: AlgorithmRegistry | None = None,
) -> dict[str, object]:
    """Serialize the current Run contract and its backend-authored evidence."""
    payload = run.model_dump(mode="json")
    retired_id = retired_algorithm_id(run)
    if retired_id is not None:
        payload["result_summary"] = None
        payload["error"] = retired_algorithm_error(retired_id)
        payload["analysis_provenance"] = {
            "contract_version": CONTRACT_VERSION,
            "status": run.status.value,
            "analysis_type": run.analysis_type,
            "official_algorithm_identity": {"algorithm_id": retired_id},
            "availability": RETIRED_ALGORITHM_ERROR_CODE,
            "extensions": [],
        }
        return payload
    payload["analysis_provenance"] = build_analysis_provenance(run, algorithm_registry=algorithm_registry)
    return payload
