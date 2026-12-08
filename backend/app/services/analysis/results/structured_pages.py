"""Bounded pages of saved dynamic results, without loading the full numerical NPZ."""

import numpy as np

from app.services.analysis.results.current_algorithm_result import require_current_result
from app.services.analysis.window_evidence import decode_window_evidence


def structured_preview_page(service, run_id: str, *, start_window: int, max_cells: int) -> dict:
    if not 1 <= max_cells <= 1_000_000 or start_window < 0:
        raise ValueError("preview page bounds are outside the allowed range")
    run = service.runs.get(run_id)
    require_current_result(run)
    structured = (run.result_summary or {}).get("structured")
    if not isinstance(structured, dict):
        raise ValueError("run does not contain a structured result")
    windows = structured.get("windows")
    if not isinstance(windows, list) or not 0 <= start_window < len(windows):
        raise ValueError("preview page does not address a saved dynamic window")
    artifacts = service.runs.list_artifacts(run_id)
    if not artifacts:
        raise KeyError(run_id)
    artifact = artifacts[0]
    store = service.runs.base.artifacts
    static = store.read_window_axes(artifact)
    axis_metadata = structured.get("axes") or {}
    axes = {}
    for name, metadata in axis_metadata.items():
        key = metadata["array_key"]
        if key not in static:
            raise ValueError("saved result is missing a declared axis")
        axes[name] = np.asarray(static[key])
    time_axis = axes.get("time_s")
    if time_axis is not None and time_axis.shape != (len(windows),):
        raise ValueError("saved time axis does not match dynamic windows")
    # time_s follows outer windows; STFT time_center_s is a fixed inner axis.
    numeric_cells = sum(value.size for name, value in axes.items() if name != "time_s")
    rows = []
    page_evidence = []
    names = None
    for chunk in store.iter_windows(artifact, start_window, min(len(windows), start_window + 128)):
        evidence_chunk = chunk.get("window_evidence_json")
        if evidence_chunk is not None:
            page_evidence.extend(decode_window_evidence(evidence_chunk))
        numeric = {name: value for name, value in chunk.items()
                   if np.issubdtype(value.dtype, np.number)}
        if not numeric or (names is not None and set(numeric) != names):
            raise ValueError("saved window arrays are missing or inconsistent")
        cells = sum(value.size for value in numeric.values()) + (1 if time_axis is not None else 0)
        if numeric_cells + cells > max_cells:
            if not rows:
                raise ValueError("one saved window exceeds the requested page cell limit")
            break
        names = set(numeric)
        numeric_cells += cells
        rows.append(numeric)
    end = start_window + len(rows)
    page_windows = [dict(window) for window in windows[start_window:end]]
    evidence = static.get("window_evidence_json")
    if evidence is not None:
        evidence = decode_window_evidence(evidence)
        if len(evidence) != len(windows):
            raise ValueError("saved window evidence does not match dynamic windows")
        page_evidence = evidence[start_window:end]
    if page_evidence:
        if len(page_evidence) != len(page_windows):
            raise ValueError("saved window evidence does not match dynamic windows")
        for window, item in zip(page_windows, page_evidence, strict=True):
            window["evidence"] = item
    if time_axis is not None:
        axes["time_s"] = time_axis[start_window:end]
    preview = {
        "run_id": run_id, "artifact": artifact.model_dump(mode="json"),
        **{key: structured.get(key) for key in (
            "output", "channel_order", "requested_range", "actual_range",
            "window_state_counts", "quality", "spectral_evidence", "calculation_trace", "failure", "official")},
        "axes": {name: service._json_values(value) for name, value in axes.items()},
        "axis_metadata": axis_metadata,
        "arrays": {name: service._json_values(np.stack([row[name] for row in rows])) for name in names},
        "array_metadata": structured.get("arrays", {}), "windows": page_windows,
        "scientific_version": run.scientific_version, "implementation_version": run.implementation_version,
    }
    return {
        "preview": preview, "start_window": start_window, "total_windows": len(windows),
        "next_window": end if end < len(windows) else None,
    }
