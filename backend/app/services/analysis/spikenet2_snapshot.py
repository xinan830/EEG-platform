"""Execution snapshot builder for standalone offline SpikeNet2 IED runs."""

from __future__ import annotations

from typing import Any

from app.scientific.contracts.execution_snapshot import (
    SnapshotCheckItem,
    SnapshotParamItem,
    independent_fixed_scope,
)
from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_MODEL_SFREQ_HZ,
    SPIKENET2_FILTERED_CONTRACT,
    SPIKENET2_MONO_19_CHANNELS,
)
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing


def build_spikenet2_execution_snapshot(
    run_dict: dict[str, Any],
) -> dict[str, Any]:
    """Assemble execution-snapshot-v1 for a SpikeNet2 run row."""
    req_start = run_dict.get("requested_start_s")
    req_end = run_dict.get("requested_end_s")
    act_start = run_dict.get("actual_start_s")
    act_end = run_dict.get("actual_end_s")
    valid_w = int(run_dict.get("valid_window_count") or 0)
    invalid_w = int(run_dict.get("invalid_window_count") or 0)
    total_w = valid_w + invalid_w
    valid_cov_s = float(run_dict.get("valid_coverage_s") or 0.0)
    coverage_ratio = (valid_w / total_w) if total_w > 0 else None

    excluded_reasons = run_dict.get("excluded_reasons") or {}
    reasons_text = "、".join(f"{k}:{v}" for k, v in excluded_reasons.items()) if isinstance(excluded_reasons, dict) and excluded_reasons else "无"

    steps = ()
    if run_dict.get("contract_version") == SPIKENET2_FILTERED_CONTRACT:
        steps = ("原采样率零相位 0.5–70 Hz 四阶 Butterworth 带通 + 50 Hz 陷波 (Q=30)，断点两侧保护 10 秒",)
    sig = extract_signal_processing(
        pipeline_mode_override="fixed_model_preprocessing",
        applied_steps_override=(
            *steps,
            "128 Hz 有理数重采样",
            "19→37 导双极+CAR 组合",
            "20–2000 µV 极值抑制",
            "线性 95% 分位归一化",
        ),
        bad_channel_policy_override="none",
        artifact_rejection_policy_override="none",
        artifact_removal_method_override="none",
        artifact_removal_applied_override=False,
        preprocessing_identity=str(run_dict.get("contract_version") or "spikenet2-fixed-v1"),
    )

    onnx_sha = str(run_dict.get("onnx_sha256") or "")
    is_filtered = run_dict.get("contract_version") == SPIKENET2_FILTERED_CONTRACT
    filter_label = "已开启 (0.5–70 Hz + 50 Hz 陷波)" if is_filtered else "关闭（原始宽带）"
    params = [
        SnapshotParamItem("run_id", "扫描运行 ID", str(run_dict.get("run_id") or "—")),
        SnapshotParamItem("bandpass_notch", "专用滤波", filter_label),
        SnapshotParamItem("model_version", "模型版本", str(run_dict.get("model_version") or "—")),
        SnapshotParamItem("contract_version", "输入契约", str(run_dict.get("contract_version") or "—")),
        SnapshotParamItem("onnx_sha256", "ONNX 校验", f"{onnx_sha[:12]}…" if len(onnx_sha) >= 12 else (onnx_sha or "—")),
        SnapshotParamItem("windows", "有效/总窗口", f"{valid_w}/{total_w}"),
        SnapshotParamItem("excluded_reasons", "排除原因", reasons_text),
    ]

    extra_checks: list[SnapshotCheckItem] = [
        SnapshotCheckItem(
            "spikenet2_non_diagnostic",
            "ok",
            "离线科研复核模型，不构成自动临床诊断",
        ),
    ]
    if run_dict.get("status") == "failed" and run_dict.get("error_message"):
        extra_checks.append(SnapshotCheckItem("spikenet2_failed", "error", str(run_dict["error_message"])))
    elif invalid_w > 0:
        extra_checks.append(SnapshotCheckItem("spikenet2_invalid_windows", "warning", f"共 {invalid_w} 个窗口因质量规则被排除"))

    return build_execution_snapshot(
        effective_evidence={
            "recording_id": str(run_dict.get("recording_id") or ""),
            "source_sha256": run_dict.get("source_sha256"),
            "algorithm_id": "spikenet2_ied",
            "algorithm_version": str(run_dict.get("model_version") or run_dict.get("contract_version") or ""),
            "requested_start_s": req_start,
            "requested_end_s": req_end,
            "effective_start_s": act_start,
            "effective_end_s": act_end,
            "effective_clean_duration_s": valid_cov_s if total_w > 0 else None,
            "original_sfreq_hz": run_dict.get("original_sfreq_hz"),
            "effective_sfreq_hz": float(SPIKENET2_MODEL_SFREQ_HZ),
            "effective_channels": list(SPIKENET2_MONO_19_CHANNELS),
            "excluded_channels": [],
            "selected_reference": "原始未投影物理信号",
            "effective_reference": "18 双极 + 19 CAR (37 导)",
            "preprocessing_identity": str(run_dict.get("contract_version") or ""),
            "input_digest": str(run_dict.get("inference_key") or "") or None,
            "quality_status": "valid" if run_dict.get("status") == "completed" else str(run_dict.get("status") or "valid"),
        },
        algorithm_label="AI 癫痫样放电检测",
        signal_processing=sig,
        algorithm_params=params,
        pipeline_kind="independent_fixed_pipeline",
        dependency_scope=independent_fixed_scope(
            "SpikeNet2 独立读取原始物理信号，排除不可用区间及坏段，不使用显示导联、显示滤波或 ICA。"
        ),
        input_unit="µV (内部转换)",
        scope_kind="full_run" if (req_start is None and req_end is None) else "interval",
        explicit_coverage_ratio=coverage_ratio,
        generated_at=str(run_dict.get("created_at") or ""),
        extra_checks=extra_checks,
    )
