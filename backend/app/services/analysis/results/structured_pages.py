"""Bounded pages of saved dynamic results, without loading the full numerical NPZ."""

from __future__ import annotations

import numpy as np

from app.services.analysis.results.current_algorithm_result import require_current_result
from app.algorithm_runtime.window_evidence import decode_window_evidence

_PAGE_MAX_WINDOWS = 4096
_EVIDENCE_MODES = {"full", "compact", "none"}
_WINDOW_EVIDENCE_ARRAYS = {"window_evidence_json", "__window_evidence_psd"}


def _is_clean_window(window: dict) -> bool:
    return window.get("state") == "Complete" and window.get("quality") == "clean"


def _compact_evidence(item: dict) -> dict:
    if not isinstance(item, dict):
        return {}
    ext = item.get("extensions")
    out: dict = {}
    if isinstance(ext, dict):
        compact_ext: dict = {}
        if "channel_failures" in ext:
            compact_ext["channel_failures"] = ext["channel_failures"]
        if "channel_warnings" in ext:
            compact_ext["channel_warnings"] = ext["channel_warnings"]
        if compact_ext:
            out["extensions"] = compact_ext
    if "channel_quality" in item and not (isinstance(out.get("extensions"), dict) and "channel_warnings" in out["extensions"]):
        out["channel_quality"] = item["channel_quality"]
    return out


def structured_preview_page(
    service,
    run_id: str,
    *,
    start_window: int,
    max_cells: int,
    evidence_mode: str = "full",
    array_keys: list[str] | None = None,
) -> dict:
    if not 1 <= max_cells <= 1_000_000 or start_window < 0:
        raise ValueError("preview page bounds are outside the allowed range")
    if evidence_mode not in _EVIDENCE_MODES:
        raise ValueError("unsupported evidence_mode")
    if array_keys is not None and not array_keys:
        raise ValueError("requested array_keys must not be empty")
    run = service.get_run_cached(run_id)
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
    axis_metadata = structured.get("axes") or {}
    axis_array_keys = {metadata["array_key"] for metadata in axis_metadata.values()}
    static = store.read_window_axes(
        artifact, include_keys=None if evidence_mode == "full" else axis_array_keys,
    )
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
    requested_set = set(array_keys) if array_keys is not None else None
    include_keys = (
        requested_set | _WINDOW_EVIDENCE_ARRAYS
        if requested_set is not None and evidence_mode != "none"
        else requested_set
    )
    exclude_keys = _WINDOW_EVIDENCE_ARRAYS if evidence_mode == "none" else None

    def _compact_excludes(s0: int, s1: int) -> set[str] | None:
        return _WINDOW_EVIDENCE_ARRAYS if all(_is_clean_window(w) for w in windows[s0:s1]) else None

    chunk_arrays: dict[str, list[np.ndarray]] = {}
    names: set[str] | None = None
    total_rows = 0
    page_evidence: list[dict] = []
    static_evidence = static.get("window_evidence_json")
    max_stop = min(len(windows), start_window + _PAGE_MAX_WINDOWS)
    chunk_iter = (
        store.iter_window_chunks(
            artifact, start_window, max_stop,
            include_keys=include_keys,
            exclude_keys=exclude_keys,
            chunk_exclude_fn=_compact_excludes if evidence_mode == "compact" else None,
        )
        if hasattr(store, "iter_window_chunks")
        else (
            (pos, pos + 1, {k: v[None, ...] for k, v in row.items()})
            for pos, row in enumerate(store.iter_windows(artifact, start_window, max_stop), start=start_window)
        )
    )
    for s0, s1, chunk in chunk_iter:
        evidence_chunk = chunk.get("window_evidence_json")
        psd_chunk = chunk.get("__window_evidence_psd")
        numeric = {
            name: value for name, value in chunk.items()
            if name not in _WINDOW_EVIDENCE_ARRAYS and not name.startswith("__")
            and (requested_set is None or name in requested_set)
            and np.issubdtype(value.dtype, np.number)
        }
        if requested_set is not None and set(numeric) != requested_set:
            raise ValueError("requested array_keys are missing from saved windows")
        if not numeric or (names is not None and set(numeric) != names):
            raise ValueError("saved window arrays are missing or inconsistent")
        names = set(numeric)
        chunk_rows = s1 - s0
        cells_per_row = sum(value[0].size for value in numeric.values()) + (1 if time_axis is not None else 0)
        fit = (max_cells - numeric_cells) // cells_per_row if cells_per_row > 0 else chunk_rows
        if fit <= 0:
            if total_rows == 0:
                raise ValueError("one saved window exceeds the requested page cell limit")
            break
        take = min(chunk_rows, fit, _PAGE_MAX_WINDOWS - total_rows)
        if take <= 0:
            break
        for name in names:
            chunk_arrays.setdefault(name, []).append(numeric[name][:take])
        numeric_cells += take * cells_per_row
        total_rows += take
        if evidence_mode == "full" and evidence_chunk is not None:
            page_evidence.extend(decode_window_evidence(
                evidence_chunk[:take], psd_chunk[:take] if psd_chunk is not None else None,
            ))
        elif evidence_mode == "compact":
            if evidence_chunk is not None:
                raw_ev = evidence_chunk[:take]
                for idx in range(take):
                    if _is_clean_window(windows[s0 + idx]):
                        page_evidence.append({})
                    else:
                        psd_row = psd_chunk[idx:idx + 1] if psd_chunk is not None else None
                        item = decode_window_evidence(raw_ev[idx:idx + 1], psd_row)[0]
                        page_evidence.append(_compact_evidence(item))
            else:
                page_evidence.extend({} for _ in range(take))
        if take < chunk_rows or total_rows >= _PAGE_MAX_WINDOWS:
            break

    end = start_window + total_rows
    page_windows = [dict(window) for window in windows[start_window:end]]
    if evidence_mode == "full" and static_evidence is not None:
        evidence = decode_window_evidence(
            static_evidence, static.get("__window_evidence_psd"),
        )
        if len(evidence) != len(windows):
            raise ValueError("saved window evidence does not match dynamic windows")
        page_evidence = evidence[start_window:end]
    elif evidence_mode == "compact" and page_evidence and any(
        not _is_clean_window(w) and not ev for w, ev in zip(page_windows, page_evidence)
    ):
        full_static = store.read_window_axes(artifact)
        if "window_evidence_json" in full_static:
            evidence = decode_window_evidence(
                full_static["window_evidence_json"], full_static.get("__window_evidence_psd"),
            )
            if len(evidence) == len(windows):
                page_evidence = [
                    {} if _is_clean_window(windows[i]) else _compact_evidence(evidence[i])
                    for i in range(start_window, end)
                ]
    if evidence_mode != "none" and page_evidence:
        if len(page_evidence) != len(page_windows):
            raise ValueError("saved window evidence does not match dynamic windows")
        for window, item in zip(page_windows, page_evidence, strict=True):
            if item or evidence_mode == "full":
                window["evidence"] = item
    if time_axis is not None:
        axes["time_s"] = time_axis[start_window:end]
    concatenated = {
        name: (chunk_arrays[name][0] if len(chunk_arrays[name]) == 1 else np.concatenate(chunk_arrays[name], axis=0))
        for name in (names or ())
    }
    preview = {
        "run_id": run_id, "artifact": artifact.model_dump(mode="json"),
        **{key: structured.get(key) for key in (
            "output", "channel_order", "requested_range", "actual_range",
            "window_state_counts", "quality", "spectral_evidence", "calculation_trace", "failure", "official")},
        "axes": {name: service._json_values(value) for name, value in axes.items()},
        "axis_metadata": axis_metadata,
        "arrays": {name: service._json_values(value) for name, value in concatenated.items()},
        "array_metadata": structured.get("arrays", {}), "windows": page_windows,
        "scientific_version": run.scientific_version, "implementation_version": run.implementation_version,
    }
    return {
        "preview": preview, "start_window": start_window, "total_windows": len(windows),
        "next_window": end if end < len(windows) else None,
    }
