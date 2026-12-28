"""Serialize typed algorithm outputs without interpreting algorithm identity."""

import json
from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import (
    DYNAMIC_ANALYSIS_RESULT_CONTRACT_VERSION,
    AlgorithmEvidence, AlgorithmResult, AlgorithmStructuredResult,
    AlgorithmStructuredSeriesResult, AlgorithmSeriesResult,
)
from app.models.official_algorithm_run import OfficialAlgorithmRunConfig
from app.algorithm_runtime.window_evidence import encode_window_evidence_arrays


_EVIDENCE_KEYS = frozenset({"source_quality", "spectral_evidence", "calculation_trace", "extensions"})


def _public_evidence(evidence: dict[str, Any]) -> dict[str, Any]:
    """Expose common evidence plus named extensions without leaking a generic bag."""
    if (
        isinstance(evidence, dict)
        and evidence.keys() <= _EVIDENCE_KEYS
        and all(isinstance(value, dict) for value in evidence.values())
        and all(isinstance(value, dict) for value in evidence.get("extensions", {}).values())
    ):
        return {
            "source_quality": evidence.get("source_quality", {}),
            "spectral_evidence": evidence.get("spectral_evidence", {}),
            "calculation_trace": evidence.get("calculation_trace", {}),
            **evidence.get("extensions", {}),
        }
    parsed = AlgorithmEvidence.model_validate(evidence)
    return {
        "source_quality": parsed.source_quality,
        "spectral_evidence": parsed.spectral_evidence,
        "calculation_trace": parsed.calculation_trace,
        **parsed.extensions,
    }


def _iapf_fit_metadata(diagnostic: Any) -> dict[str, object]:
    return diagnostic.metadata.model_dump(mode="json")


def _iapf_static_fit_artifact(diagnostic: Any) -> tuple[dict[str, object], dict[str, np.ndarray]]:
    prefix = "iapf_fit_"
    arrays = {f"axis_{prefix}{name}": np.asarray(value) for name, value in diagnostic.axes.items()}
    arrays.update({f"{prefix}{name}": np.asarray(value) for name, value in diagnostic.arrays.items()})
    arrays[f"{prefix}metadata_json"] = np.asarray(json.dumps(
        _iapf_fit_metadata(diagnostic), ensure_ascii=False, sort_keys=True, allow_nan=False,
    ))
    axes = {name: {"array_key": f"axis_{prefix}{name}", "unit": diagnostic.axis_units[name],
                   "length": int(np.asarray(value).size)} for name, value in diagnostic.axes.items()}
    curves = {name: {"array_key": f"{prefix}{name}", "unit": diagnostic.array_units[name],
                     "shape": list(np.asarray(value).shape)}
              for name, value in diagnostic.arrays.items()}
    return {"schema": diagnostic.metadata.schema_id, "axes": axes, "arrays": curves,
            "metadata_array_key": f"{prefix}metadata_json"}, arrays


def _iapf_series_fit_artifact(diagnostics: list[Any]) -> tuple[dict[str, object], dict[str, np.ndarray]]:
    available = [item for item in diagnostics if item is not None]
    axes_source = next((item for item in available if "observed_frequency_hz" in item.axes), None)
    fit_source = next((item for item in available if "fit_frequency_hz" in item.axes), None)
    arrays: dict[str, np.ndarray] = {}
    axis_meta: dict[str, object] = {}
    for name, source in (("observed_frequency_hz", axes_source), ("fit_frequency_hz", fit_source)):
        if source is None:
            continue
        axis = np.asarray(source.axes[name])
        if any(name in item.axes and not np.array_equal(axis, item.axes[name]) for item in available):
            raise ValueError("IAPF diagnostic frequency axis changed within one Run")
        key = f"axis_iapf_fit_{name}"
        arrays[key] = axis
        axis_meta[name] = {"array_key": key, "unit": source.axis_units[name], "length": int(axis.size)}

    array_meta: dict[str, object] = {}
    curve_names = sorted({name for item in available for name in item.arrays})
    for name in curve_names:
        source = next(item for item in available if name in item.arrays)
        axis_name = "observed_frequency_hz" if name in {"psd_v2_per_hz", "observed_log10_psd"} else "fit_frequency_hz"
        axis = arrays.get(f"axis_iapf_fit_{axis_name}")
        if axis is None:
            continue
        values = np.full((len(diagnostics), len(axis)), np.nan, dtype=np.float64)
        for index, item in enumerate(diagnostics):
            if item is not None and name in item.arrays:
                values[index] = np.asarray(item.arrays[name], dtype=np.float64)
        key = f"iapf_fit_{name}"
        arrays[key] = values
        array_meta[name] = {"array_key": key, "unit": source.array_units[name],
                            "shape": list(values.shape)}
    arrays["iapf_fit_observed_available"] = np.asarray(
        [item is not None and item.metadata.observed_available for item in diagnostics], dtype=bool,
    )
    arrays["iapf_fit_curves_available"] = np.asarray(
        [item is not None and "model_fit_log10" in item.arrays for item in diagnostics], dtype=bool,
    )
    arrays["iapf_fit_metadata_json"] = np.asarray([
        json.dumps(_iapf_fit_metadata(item), ensure_ascii=False, sort_keys=True, allow_nan=False)
        if item is not None else "null" for item in diagnostics
    ])
    return {"schema": "iapf-fit-v1", "axes": axis_meta, "arrays": array_meta,
            "observed_available_key": "iapf_fit_observed_available",
            "curves_available_key": "iapf_fit_curves_available",
            "metadata_array_key": "iapf_fit_metadata_json",
            "window_count": len(diagnostics)}, arrays


def _serialize_algorithm_result(result: AlgorithmResult, algorithm_id: str, label: str) -> dict[str, object]:
    evidence = _public_evidence(result.evidence)
    quality = {"status": result.quality, "reasons": [result.failure.code] if result.failure else []}
    payload: dict[str, object] = {
        "output": {"id": algorithm_id, "label": label, "value": result.value, "unit": result.unit, "quality": quality},
        "channel": result.channel,
        "actual_range": result.actual_range,
        "requested_range": result.requested_range,
        "source_quality": evidence["source_quality"],
        "spectral_evidence": evidence["spectral_evidence"],
        "calculation_trace": evidence["calculation_trace"],
        "official": {"algorithm_id": algorithm_id, **evidence},
        "chart": {"kind": "none"},
        "quality": quality,
        "failure": result.failure.model_dump(mode="json") if result.failure else None,
    }
    if result.output_values is not None:
        payload["band_values"] = result.output_values
        payload["chart"] = {"kind": "band_share", "values": result.output_values, "unit": result.unit}
    diagnostic = getattr(result, "fit_diagnostics", None)
    if diagnostic is not None:
        fit_metadata, _ = _iapf_static_fit_artifact(diagnostic)
        payload["iapf_fit"] = fit_metadata
    return payload


def _structured_artifact_arrays(
    result: AlgorithmStructuredResult | AlgorithmStructuredSeriesResult,
) -> tuple[dict[str, np.ndarray], dict[str, str], dict[str, dict[str, object]]]:
    """Pack declared axes and arrays once, preserving their units and coordinates."""
    arrays = {name: np.asarray(value) for name, value in result.arrays.items()}
    units = dict(result.array_units)
    axes = {}
    for name, value in result.axes.items():
        axis = np.asarray(value)
        key = f"axis_{name}"
        if key in arrays:
            raise ValueError(f"structured array {key!r} collides with a stored axis")
        arrays[key] = axis
        units[key] = result.axis_units[name]
        axes[name] = {"array_key": key, "unit": units[key], "length": int(axis.size)}
    return arrays, units, axes


def _serialize_structured_result(result: AlgorithmStructuredResult, algorithm_id: str, label: str) -> tuple[dict[str, object], dict[str, np.ndarray]]:
    """Keep structured axes/arrays in the artifact boundary, not JSON."""
    evidence = _public_evidence(result.evidence)
    arrays, array_units, axis_metadata = _structured_artifact_arrays(result)
    quality = {"status": result.quality, "reasons": [result.failure.code] if result.failure else []}
    return {
        "output": {"id": algorithm_id, "label": label, "kind": result.output_kind, "quality": quality},
        "requested_range": result.requested_range,
        "actual_range": result.actual_range,
        "mode": "static",
        "channel_order": result.channel_order,
        "requested_range": result.requested_range,
        "actual_range": result.actual_range,
        "axes": axis_metadata,
        "arrays": {
            name: {"unit": array_units[name], "shape": list(value.shape)}
            for name, value in arrays.items()
        },
        "source_quality": evidence["source_quality"],
        "spectral_evidence": evidence["spectral_evidence"],
        "calculation_trace": evidence["calculation_trace"],
        "official": {"algorithm_id": algorithm_id, **evidence},
        "quality": quality,
        "failure": result.failure.model_dump(mode="json") if result.failure else None,
    }, arrays


def _serialize_structured_series_result(
    result: AlgorithmStructuredSeriesResult,
    algorithm_id: str,
    label: str,
) -> tuple[dict[str, object], dict[str, np.ndarray]]:
    """Persist dynamic matrices and per-window JSON evidence in the artifact."""
    evidence = _public_evidence(result.evidence)
    arrays, array_units, axis_metadata = _structured_artifact_arrays(result)
    arrays.update(encode_window_evidence_arrays(result.windows, compact_spectral_evidence=result.compact_spectral_window_evidence))
    array_units["window_evidence_json"] = "json"
    if "__window_evidence_psd" in arrays:
        array_units["__window_evidence_psd"] = "uV^2/Hz"
    quality = {"status": result.quality, "reasons": [result.failure.code] if result.failure else []}
    state_counts: dict[str, int] = {}
    for window in result.windows:
        state_counts[window.state] = state_counts.get(window.state, 0) + 1
    return {
        "output": {"id": algorithm_id, "label": label, "kind": result.output_kind, "mode": "dynamic", "quality": quality},
        "channel_order": result.channel_order,
        "requested_range": result.requested_range,
        "actual_range": result.actual_range,
        "axes": axis_metadata,
        "arrays": {
            name: {
                "unit": array_units[name],
                "shape": [] if name == "window_evidence_json" else list(value.shape),
            }
            for name, value in arrays.items() if not name.startswith("__")
        },
        "windows": [
            {
                "start_sample": window.start_sample,
                "end_sample": window.end_sample,
                "start_s": window.start_s,
                "end_s": window.end_s,
                "state": window.state,
                "quality": window.quality,
                "failure": window.failure.model_dump(mode="json") if window.failure is not None else None,
                "provenance": window.provenance,
            }
            for window in result.windows
        ],
        "window_state_counts": state_counts,
        "source_quality": evidence["source_quality"],
        "spectral_evidence": evidence["spectral_evidence"],
        "calculation_trace": evidence["calculation_trace"],
        "official": {"algorithm_id": algorithm_id, **evidence},
        "quality": quality,
        "failure": result.failure.model_dump(mode="json") if result.failure else None,
    }, arrays




def _serialize_algorithm_series(
    result: AlgorithmSeriesResult, config: OfficialAlgorithmRunConfig, label: str,
) -> tuple[dict[str, object], dict[str, np.ndarray], str]:
    """Serialize scalar series with the current public point/evidence contract."""
    points = []
    values = []
    for index, (value, time_s, window, quality, failure) in enumerate(zip(result.values, result.time_s, result.windows, result.quality, result.failures, strict=True)):
        evidence = _public_evidence(result.point_evidence[index])
        analysis_state = result.states[index]
        point = {"result_contract_version": DYNAMIC_ANALYSIS_RESULT_CONTRACT_VERSION,
                 "time_s": time_s, "window_start_s": window["start_s"], "window_end_s": window["end_s"],
                 "quality": {"status": quality, "reasons": [failure.code] if failure else []},
                 "output": {"id": config.algorithm_id, "label": label, "value": value, "unit": result.unit, "quality": {"status": quality, "reasons": [failure.code] if failure else []}},
                 "channel": result.channel, "source_quality": evidence.get("source_quality", {}),
                 "spectral_evidence": evidence.get("spectral_evidence", {}), "analysis_state": analysis_state,
                 "failure": failure.model_dump(mode="json") if failure else None,
                 "calculation_trace": evidence.get("calculation_trace", {}),
                 "official": {"algorithm_id": config.algorithm_id, **evidence}, "chart": {"kind": "none"}}
        if index < len(result.output_values):
            point["band_values"] = result.output_values[index]
        points.append(point)
        values.append(np.nan if value is None else float(value))
    first = points[0] if points else {"output": {"id": config.algorithm_id, "label": label, "value": None, "unit": result.unit}, "channel": result.channel}
    latest_evidence = _public_evidence(result.point_evidence[-1]) if result.point_evidence else _public_evidence({})
    metric = {
        "result_contract_version": DYNAMIC_ANALYSIS_RESULT_CONTRACT_VERSION,
        "mode": "dynamic", "output": first["output"], "channel": result.channel,
        "actual_range": {"start_s": config.time.start_s, "end_s": config.time.end_s},
        "dynamic_contract": {"window_s": config.dynamic_window_s,
                             "step_s": config.refresh_step_s, "alignment": "window_end"},
        "series": points, "source_quality": latest_evidence.get("source_quality", {}),
        "spectral_evidence": latest_evidence.get("spectral_evidence", {}),
        "official": {"algorithm_id": config.algorithm_id},
        "chart": {"kind": "metric_trend",
                  "x_axis": {"label": "时间", "unit": "s", "field": "time_s"},
                  "y_axis": {"label": label, "unit": result.unit}},
    }
    arrays = {"metric_time_s": np.asarray(result.time_s, dtype=float),
              "metric_values": np.asarray(values, dtype=float)}
    fit_diagnostics = getattr(result, "fit_diagnostics", None)
    if fit_diagnostics:
        fit_metadata, fit_arrays = _iapf_series_fit_artifact(fit_diagnostics)
        metric["iapf_fit"] = fit_metadata
        arrays.update(fit_arrays)
    return {"metric": metric}, arrays, result.unit
