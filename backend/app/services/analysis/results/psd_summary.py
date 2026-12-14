"""Backend-owned full-recording PSD summary projection from saved dynamic or static Runs."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from app.algorithms.psd.runner import PsdAlgorithm
from app.models.run import AnalysisRun
from app.services.analysis.runs.artifacts import WindowIndexUnavailable


def _json_safe(value: Any) -> Any:
    if isinstance(value, (float, np.floating)):
        scalar = float(value)
        return scalar if math.isfinite(scalar) else None
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, np.ndarray):
        return [_json_safe(item) for item in value.tolist()]
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    return value


def _window_is_eligible(window: object) -> bool:
    if not isinstance(window, dict):
        return False
    state = str(window.get("state", "Unavailable"))
    quality = str(window.get("quality", "unavailable")).lower()
    return (
        state not in {"Rejected", "Unavailable"}
        and quality not in {"gate_failed", "rejected", "unavailable", "failed"}
    )


def _validate_psd_summary_contract(
    run: AnalysisRun,
    structured: dict[str, object],
) -> tuple[list[str], str]:
    algorithm_id = str((run.config or {}).get("algorithm_id", ""))
    if run.analysis_type != "official_algorithm" or algorithm_id != "psd":
        raise ValueError("当前分析运行不是官方 PSD 结果")

    channel_order = [str(item) for item in (structured.get("channel_order") or [])]
    if not channel_order:
        raise ValueError("PSD 结构化结果缺少有序通道列表")

    axis_metadata = structured.get("axes") or {}
    freq_meta = axis_metadata.get("frequency_hz") if isinstance(axis_metadata, dict) else None
    freq_key = freq_meta.get("array_key") if isinstance(freq_meta, dict) else "axis_frequency_hz"
    if not freq_key:
        raise ValueError("PSD 结果缺少频率轴声明")

    array_metadata = structured.get("arrays") or {}
    psd_meta = array_metadata.get("psd") if isinstance(array_metadata, dict) else None
    psd_unit = psd_meta.get("unit") if isinstance(psd_meta, dict) else None
    if psd_unit != "V^2/Hz":
        raise ValueError("PSD 结果单位必须为 V^2/Hz")
    return channel_order, str(freq_key)


def _finalize_psd_summary(
    run: AnalysisRun,
    structured: dict[str, object],
    channel_order: list[str],
    frequencies: np.ndarray,
    mean_psd: np.ndarray,
    valid_by_channel: dict[str, int],
    total_windows: int,
    valid_windows: int,
    aggregation: str,
) -> dict[str, object]:
    channel_count = len(channel_order)
    band_shares = np.full((channel_count, 5), np.nan, dtype=float)
    channel_quality: dict[str, dict[str, object]] = {}

    for channel_index, channel in enumerate(channel_order):
        valid_count = valid_by_channel[channel]
        if valid_count == 0:
            channel_quality[channel] = {
                "status": "unavailable",
                "reasons": ["no_valid_windows"],
                "valid_windows": 0,
                "total_windows": total_windows,
            }
            continue
        band_shares[channel_index] = PsdAlgorithm._band_shares(frequencies, mean_psd[channel_index])
        channel_quality[channel] = {
            "status": "clean" if valid_count == total_windows else "warning",
            "reasons": [] if valid_count == total_windows else ["partial_window_coverage"],
            "valid_windows": valid_count,
            "total_windows": total_windows,
        }

    any_channel_valid = any(count > 0 for count in valid_by_channel.values())
    all_channels_full = total_windows > 0 and all(count == total_windows for count in valid_by_channel.values())
    status = "available" if any_channel_valid else "unavailable"
    quality = "clean" if all_channels_full else ("partial" if any_channel_valid else "unavailable")
    actual_range = structured.get("actual_range") or structured.get("requested_range")
    requested_range = structured.get("requested_range")

    return {
        "run_id": run.run_id,
        "recording_id": run.recording_id,
        "status": status,
        "quality": quality,
        "aggregation": aggregation,
        "total_windows": total_windows,
        "valid_windows": valid_windows,
        "valid_windows_by_channel": valid_by_channel,
        "channel_order": channel_order,
        "requested_range": requested_range,
        "actual_range": actual_range,
        "axes": {"frequency_hz": _json_safe(frequencies)},
        "axis_units": {"frequency_hz": "Hz"},
        "arrays": {
            "psd": _json_safe(mean_psd),
            "band_share": _json_safe(band_shares),
        },
        "array_units": {"psd": "V^2/Hz", "band_share": "ratio"},
        "evidence": {
            "calculation_trace": {
                "algorithm": "welch_psd_run_summary",
                "aggregation": aggregation,
                "total_windows": total_windows,
                "valid_windows": valid_windows,
            },
            "extensions": {
                "channel_quality": {"by_channel": channel_quality},
            },
        },
        "scientific_version": run.scientific_version,
        "implementation_version": run.implementation_version,
    }


def build_psd_run_summary_streaming(
    run: AnalysisRun,
    artifact: Any,
    store: Any,
    structured: dict[str, object],
) -> dict[str, object]:
    """Stream saved per-window PSD chunks with O(C * F) memory; fall back for static Runs without window index."""
    channel_order, freq_key = _validate_psd_summary_contract(run, structured)
    windows = structured.get("windows") if isinstance(structured.get("windows"), list) else None
    if not windows:
        return build_psd_run_summary(run, store.read_npz(artifact), structured)
    try:
        static = store.read_window_axes(artifact)
        if freq_key not in static:
            raise ValueError("PSD 静态轴缺少频率轴")
        frequencies = np.asarray(static[freq_key], dtype=float)
        if frequencies.ndim != 1 or frequencies.size < 2 or not np.isfinite(frequencies).all():
            raise ValueError("PSD 频率轴无效")

        channel_count = len(channel_order)
        freq_count = frequencies.size
        total_windows = len(windows)
        sum_psd = np.zeros((channel_count, freq_count), dtype=float)
        valid_counts = np.zeros(channel_count, dtype=int)
        valid_windows = 0

        for start, stop, chunk in store.iter_window_chunks(
            artifact, 0, total_windows, include_keys={"psd"},
        ):
            if "psd" not in chunk:
                raise ValueError("PSD 窗口缺少功率谱矩阵")
            window_psd = np.asarray(chunk["psd"], dtype=float)
            chunk_windows = stop - start
            if window_psd.shape != (chunk_windows, channel_count, freq_count):
                raise ValueError("动态 PSD 窗口矩阵形状与通道或频率轴不一致")
            eligible = np.fromiter(
                (_window_is_eligible(item) for item in windows[start:stop]),
                dtype=bool,
                count=chunk_windows,
            )
            valid = np.isfinite(window_psd).all(axis=2) & eligible[:, None]
            sum_psd += np.where(valid[:, :, None], window_psd, 0.0).sum(axis=0)
            valid_counts += valid.sum(axis=0)
            valid_windows += int(np.any(valid, axis=1).sum())

        mean_psd = np.full((channel_count, freq_count), np.nan, dtype=float)
        for idx in range(channel_count):
            if valid_counts[idx] > 0:
                mean_psd[idx] = sum_psd[idx] / float(valid_counts[idx])
        valid_by_channel = {channel: int(valid_counts[idx]) for idx, channel in enumerate(channel_order)}
        return _finalize_psd_summary(
            run, structured, channel_order, frequencies, mean_psd,
            valid_by_channel, total_windows, valid_windows, "mean_over_valid_dynamic_windows",
        )
    except WindowIndexUnavailable:
        return build_psd_run_summary(run, store.read_npz(artifact), structured)


def build_psd_run_summary(
    run: AnalysisRun,
    arrays: dict[str, np.ndarray],
    structured: dict[str, object],
) -> dict[str, object]:
    """Aggregate an already-computed PSD Run across valid dynamic windows without re-reading EEG."""
    channel_order, freq_key = _validate_psd_summary_contract(run, structured)
    if freq_key not in arrays or "psd" not in arrays:
        raise ValueError("PSD 结果缺少频率轴或功率谱矩阵")

    frequencies = np.asarray(arrays[freq_key], dtype=float)
    raw_psd = np.asarray(arrays["psd"], dtype=float)
    if frequencies.ndim != 1 or frequencies.size < 2 or not np.isfinite(frequencies).all():
        raise ValueError("PSD 频率轴无效")

    channel_count = len(channel_order)
    freq_count = frequencies.size
    if raw_psd.ndim == 2:
        if raw_psd.shape != (channel_count, freq_count):
            raise ValueError("静态 PSD 矩阵形状与通道或频率轴不一致")
        window_matrix = raw_psd[np.newaxis, :, :]
        eligible_mask = np.array([True], dtype=bool)
        aggregation = "static_single_window"
    elif raw_psd.ndim == 3:
        if raw_psd.shape[1:] != (channel_count, freq_count):
            raise ValueError("动态 PSD 矩阵形状与通道或频率轴不一致")
        window_matrix = raw_psd
        windows = structured.get("windows") if isinstance(structured.get("windows"), list) else []
        if windows and len(windows) == raw_psd.shape[0]:
            eligible_mask = np.array([_window_is_eligible(item) for item in windows], dtype=bool)
        else:
            eligible_mask = np.ones(raw_psd.shape[0], dtype=bool)
        aggregation = "mean_over_valid_dynamic_windows"
    else:
        raise ValueError("PSD 矩阵维度不受支持")

    total_windows = int(window_matrix.shape[0])
    mean_psd = np.full((channel_count, freq_count), np.nan, dtype=float)
    valid_by_channel: dict[str, int] = {}
    window_has_any_valid = np.zeros(total_windows, dtype=bool)

    for channel_index, channel in enumerate(channel_order):
        channel_rows = window_matrix[:, channel_index, :]
        finite_rows = eligible_mask & np.isfinite(channel_rows).all(axis=1)
        valid_count = int(np.sum(finite_rows))
        valid_by_channel[channel] = valid_count
        window_has_any_valid |= finite_rows
        if valid_count > 0:
            mean_psd[channel_index] = np.mean(channel_rows[finite_rows], axis=0)

    return _finalize_psd_summary(
        run, structured, channel_order, frequencies, mean_psd,
        valid_by_channel, total_windows, int(np.sum(window_has_any_valid)), aggregation,
    )


def normalize_window_axes(preview: dict[str, object]) -> dict[str, object]:
    raw_axes = preview.get("axes") or {}
    axis_metadata = preview.get("axis_metadata") or {}
    logical_axes = dict(raw_axes) if isinstance(raw_axes, dict) else {}
    if isinstance(axis_metadata, dict) and isinstance(raw_axes, dict):
        for logical_name, metadata in axis_metadata.items():
            array_key = metadata.get("array_key") if isinstance(metadata, dict) else None
            if array_key and array_key in raw_axes and logical_name not in logical_axes:
                logical_axes[logical_name] = raw_axes[array_key]
    return logical_axes


def psd_summary_topomap_payload(summary: dict[str, object]) -> dict[str, object]:
    return {
        "result": {
            "arrays": summary.get("arrays"),
            "array_units": summary.get("array_units"),
            "evidence": summary.get("evidence"),
            "provenance": {"scope": "full_run_summary", "aggregation": summary.get("aggregation")},
            "axes": summary.get("axes"),
            "axis_units": summary.get("axis_units"),
            "quality": summary.get("quality"),
        },
        "channel_order": list(summary.get("channel_order") or []),
        "identity": {
            "scientific_version": summary.get("scientific_version"),
            "implementation_identity": summary.get("implementation_version"),
        },
    }
