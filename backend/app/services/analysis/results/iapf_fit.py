"""Read exactly one saved IAPF diagnostic; never load EEG or refit a model."""

from functools import lru_cache
import json

import numpy as np

from app.scientific.contracts.iapf_fit import IapfFitArtifact, IapfFitMetadata
from app.core.recording_time import cursor_sample_from_seconds
from app.models.iapf_fit import IapfFitResponse
from app.models.result_window import SavedResultWindow
from app.models.run import RunStatus
from app.services.analysis.results.current_algorithm_result import InvalidCurrentResultError, require_current_result
from app.services.analysis.results.result_window_index import SavedWindowIndex

MAX_FIT_CELLS = 2048


class IapfFitParameterError(ValueError):
    """The caller's cursor does not match the Run analysis mode."""


@lru_cache(maxsize=32)
def _cached_window_index(
    run_id: str,
    sfreq: float,
    duration: int,
    bounds: tuple[tuple[float, float], ...],
) -> SavedWindowIndex:
    windows = [SavedResultWindow(
        window_id=f"iapf-{index}", window_index=index,
        start_sample=int(round(start_s * sfreq)),
        end_sample=int(round(end_s * sfreq)),
        window_state="Complete", quality_status="valid",
    ) for index, (start_s, end_s) in enumerate(bounds)]
    return SavedWindowIndex(duration, windows)


def read_iapf_fit(service, run_id: str, *, cursor_s: float | None = None) -> IapfFitResponse:
    """A missing Run is 404; malformed or stale diagnostic payloads are 409."""
    run = service.runs.get(run_id)
    try:
        require_current_result(run)
        return _read_saved_fit(service, run, cursor_s=cursor_s)
    except (KeyError, TypeError, InvalidCurrentResultError) as exc:
        raise ValueError("当前运行的 IAPF 拟合诊断缺失或不兼容") from exc


def _read_saved_fit(service, run, *, cursor_s: float | None) -> IapfFitResponse:
    run_id = run.run_id
    registry = service.runs.algorithm_runtime_registry
    current = registry.get("iapf").manifest
    summary = run.result_summary or {}
    if (run.status != RunStatus.COMPLETED or run.config.get("algorithm_id") != "iapf"
            or run.scientific_version != current.scientific_version
            or summary.get("implementation_identity") != current.implementation_identity):
        raise ValueError("当前运行没有可读取的当前版本 IAPF 拟合诊断")
    metric = summary.get("metric") or {}
    declaration = metric.get("iapf_fit")
    if not isinstance(declaration, dict) or declaration.get("schema") != "iapf-fit-v1":
        raise ValueError("当前运行缺少 IAPF 拟合诊断产物声明")
    response = dict(run_id=run.run_id, recording_id=run.recording_id,
                    scientific_version=run.scientific_version,
                    implementation_identity=current.implementation_identity)
    window_index = None
    expected_range = metric.get("actual_range")
    if metric.get("mode") == "dynamic":
        if cursor_s is None:
            raise IapfFitParameterError("动态 IAPF 诊断需要文件绝对 cursor_s")
        recording = service.runs.recordings.require_recording(run.recording_id)
        sfreq = float(recording.sfreq)
        duration = int(round(float(recording.duration_s) * sfreq))
        sample = cursor_sample_from_seconds(cursor_s, int(round(sfreq)), duration)
        points = metric.get("series", [])
        bounds = tuple((float(point["window_start_s"]), float(point["window_end_s"])) for point in points)
        selection = _cached_window_index(run_id, sfreq, duration, bounds).select(sample)
        if selection.window is None:
            return IapfFitResponse(**response, status="not_reached", reason="NO_COMPLETED_WINDOW")
        window_index = selection.window.window_index
        point = points[window_index]
        expected_range = {"start_s": point["window_start_s"], "end_s": point["window_end_s"]}
    elif cursor_s is not None:
        raise IapfFitParameterError("静态 IAPF 诊断不接受 cursor_s")
    artifacts = service.runs.list_artifacts(run_id)
    if not artifacts:
        raise ValueError("当前运行缺少诊断产物")
    store = service.runs.base.artifacts
    if window_index is None:
        if artifacts[0].byte_size > 8 * 1024 * 1024:
            raise ValueError("静态 IAPF 诊断产物超过读取上限")
        values = store.read_npz(artifacts[0])
    else:
        values = {**store.read_window_axes(artifacts[0]),
                  **store.read_window(artifacts[0], window_index)}
    key = declaration.get("metadata_array_key")
    if key not in values:
        raise ValueError("诊断元数据缺失")
    raw_metadata = json.loads(str(np.asarray(values[key]).item()))
    if raw_metadata is None:
        return IapfFitResponse(**response, status="unavailable", window_index=window_index,
                               reason="INPUT_REJECTED")
    metadata = IapfFitMetadata.model_validate(raw_metadata)
    if metadata.channel != metric.get("channel") or metadata.actual_range != expected_range:
        raise ValueError("诊断通道或绝对时间与当前窗口不一致")
    has_observed = bool(np.asarray(values.get(declaration.get("observed_available_key"), True)).item())
    has_fit = bool(np.asarray(values.get(declaration.get("curves_available_key"),
                                            metadata.fit_status in {"available", "rejected"})).item())
    axes, curves, axis_units, array_units = {}, {}, {}, {}
    for name, item in declaration["axes"].items():
        if (name == "fit_frequency_hz" and not has_fit) or not has_observed:
            continue
        axes[name] = np.asarray(values[item["array_key"]], dtype=float)
        axis_units[name] = item["unit"]
    for name, item in declaration["arrays"].items():
        if (name not in {"psd_v2_per_hz", "observed_log10_psd"} and not has_fit) or not has_observed:
            continue
        curves[name] = np.asarray(values[item["array_key"]], dtype=float)
        array_units[name] = item["unit"]
    if sum(value.size for value in (*axes.values(), *curves.values())) > MAX_FIT_CELLS:
        raise ValueError("诊断超过单窗 2048 cells 读取上限")
    fit = IapfFitArtifact(metadata=metadata, axes=axes, axis_units=axis_units,
                          arrays=curves, array_units=array_units)
    return IapfFitResponse(**response, status="available", window_index=window_index,
                           metadata=metadata, axes={k: v.tolist() for k, v in fit.axes.items()},
                           axis_units=axis_units, arrays={k: v.tolist() for k, v in fit.arrays.items()},
                           array_units=array_units)
