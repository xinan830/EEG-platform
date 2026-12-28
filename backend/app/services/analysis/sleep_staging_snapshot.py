"""Execution snapshot builder for standalone YASA sleep staging responses."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from app.scientific.contracts.execution_snapshot import (
    SnapshotParamItem,
    independent_fixed_scope,
)
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing


def build_sleep_staging_execution_snapshot(
    *,
    recording_id: str,
    source_sha256: str,
    algorithm_version: str,
    sfreq_hz: float,
    epoch_count: int,
    epoch_duration_s: float,
    trailing_unscored_s: float,
    engine_name: str,
    engine_version: str,
    classifier_model_id: str,
    modality_mode: str,
    eeg_channel: str,
    eog_channel: str | None,
    emg_channel: str | None,
    effective_montage: str | None,
    analysis_reference: str | None,
    signal_view_sha256: str | None,
    warnings: Sequence[str] = (),
) -> dict[str, Any]:
    """Assemble execution-snapshot-v1 for a completed sleep staging result."""
    selected_chs = [eeg_channel]
    if eog_channel:
        selected_chs.append(eog_channel)
    if emg_channel:
        selected_chs.append(emg_channel)
    scored_s = float(epoch_count * epoch_duration_s)
    total_s = scored_s + float(trailing_unscored_s)
    return build_execution_snapshot(
        effective_evidence={
            "recording_id": str(recording_id),
            "source_sha256": source_sha256,
            "algorithm_id": "sleep_staging",
            "algorithm_version": algorithm_version,
            "requested_start_s": 0.0,
            "requested_end_s": total_s,
            "effective_start_s": 0.0,
            "effective_end_s": scored_s,
            "effective_clean_duration_s": scored_s,
            "original_sfreq_hz": float(sfreq_hz),
            "effective_sfreq_hz": 100.0,
            "effective_channels": selected_chs,
            "excluded_channels": [],
            "selected_reference": str(analysis_reference or "原始物理信号"),
            "effective_reference": "原始宽带物理 V",
            "preprocessing_identity": str(signal_view_sha256 or ""),
            "input_digest": str(signal_view_sha256 or "") or None,
            "quality_status": "valid",
        },
        algorithm_label="睡眠分期",
        signal_processing=extract_signal_processing(
            pipeline_mode_override="fixed_model_preprocessing",
            applied_steps_override=(
                "原始宽带物理 V 输入",
                "YASA 内部 100 Hz 重采样",
                "0.4–30 Hz 带通滤波",
                "30 s Epoch 分期",
            ),
            preprocessing_identity=str(classifier_model_id or ""),
        ),
        algorithm_params=[
            SnapshotParamItem("engine", "分期引擎", f"{engine_name} {engine_version}"),
            SnapshotParamItem("modality_mode", "输入模态", str(modality_mode)),
            SnapshotParamItem("eeg_channel", "EEG 通道", eeg_channel),
            SnapshotParamItem("eog_channel", "EOG 通道", eog_channel or "无"),
            SnapshotParamItem("emg_channel", "EMG 通道", emg_channel or "无"),
            SnapshotParamItem("epochs", "Epoch 数", f"{epoch_count} (尾部未判期 {trailing_unscored_s:.1f} s)"),
        ],
        pipeline_kind="independent_fixed_pipeline",
        dependency_scope=independent_fixed_scope(
            "睡眠分期直接读取原始宽带物理 V 信号并在 YASA 内部执行 100 Hz 重采样与 0.4–30 Hz 滤波，不受前端显示导联、1–50 Hz 滤波或 ICA 设置影响。"
        ),
        input_unit="V (内部转换)",
        scope_kind="full_run",
        selected_montage_id=effective_montage,
        warnings=warnings,
    )
