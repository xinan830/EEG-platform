"""Unified builder for backend-authored execution-snapshot-v1 payloads."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from app.core.execution_snapshot_extractors import (
    anonymize_recording_key,
    build_standard_quality_checks,
    extract_signal_processing,
    normalize_reference_label,
    utc_now_iso,
)
from app.core.execution_snapshot_contract import (
    EXECUTION_SNAPSHOT_SCHEMA_VERSION,
    AnalysisExecutionSnapshot,
    SnapshotCheckItem,
    SnapshotDataInput,
    SnapshotDependencyScope,
    SnapshotLevel,
    SnapshotParamItem,
    SnapshotPipelineKind,
    SnapshotReproducibility,
    SnapshotScopeKind,
    SnapshotSignalProcessing,
    SnapshotTimeWindow,
    standard_preprocessing_scope,
    stft_scope,
)

_RUN_ALGORITHM_LABELS = {
    "psd": "PSD 功率谱",
    "rbp": "RBP 相对频段功率",
    "stft": "STFT 时频分析",
    "band_ratio": "自定义频段比",
    "peak_frequency": "峰频分析",
    "faa": "FAA 额叶不对称",
    "iapf": "IAPF 个体化 Alpha 峰频",
    "theta_beta": "Theta/Beta 比值",
    "brainbeat": "BrainBeat 脑节律",
    "brainbeat_individualized": "个体化 BrainBeat",
    "meditation_feedback": "冥想反馈",
    "fatigue_index": "疲劳指数",
    "cortical_hai": "1/f · HAI 指数",
}


def _compute_overall_status(checks: Sequence[SnapshotCheckItem], input_status: SnapshotLevel) -> SnapshotLevel:
    levels = {item.level for item in checks}
    levels.add(input_status)
    if "error" in levels:
        return "error"
    if "warning" in levels:
        return "warning"
    return "ok"


def _compute_coverage_ratio(
    duration_s: float | None,
    clean_duration_s: float | None,
    explicit_ratio: float | None = None,
) -> float | None:
    if explicit_ratio is not None:
        return max(0.0, min(1.0, float(explicit_ratio)))
    if duration_s is None or duration_s <= 0 or clean_duration_s is None:
        return None
    return max(0.0, min(1.0, float(clean_duration_s) / float(duration_s)))


def build_execution_snapshot(
    *,
    effective_evidence: Mapping[str, Any],
    algorithm_label: str,
    signal_processing: SnapshotSignalProcessing,
    algorithm_params: Sequence[SnapshotParamItem] = (),
    pipeline_kind: SnapshotPipelineKind = "standard_preprocessing",
    dependency_scope: SnapshotDependencyScope | None = None,
    original_channel_count: int | None = None,
    input_unit: str = "µV",
    input_status: SnapshotLevel | None = None,
    scope_kind: SnapshotScopeKind = "window",
    rejected_artifact_duration_s: float | None = None,
    explicit_coverage_ratio: float | None = None,
    selected_montage_id: str | None = None,
    warnings: Sequence[str] = (),
    extra_checks: Sequence[SnapshotCheckItem] = (),
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Assemble a standardized execution-snapshot-v1 dict from real backend evidence."""
    ev = effective_evidence
    eff_channels = tuple(str(ch) for ch in (ev.get("effective_channels") or ()))
    excl_channels = tuple(str(ch) for ch in (ev.get("excluded_channels") or ()))
    orig_count = original_channel_count
    if orig_count is None:
        orig_count = len(eff_channels) + len(excl_channels) if (eff_channels or excl_channels) else None

    req_start = ev.get("requested_start_s")
    req_end = ev.get("requested_end_s")
    eff_start = ev.get("effective_start_s")
    eff_end = ev.get("effective_end_s")
    duration_s = None
    if eff_start is not None and eff_end is not None:
        duration_s = max(0.0, float(eff_end) - float(eff_start))
    elif req_start is not None and req_end is not None:
        duration_s = max(0.0, float(req_end) - float(req_start))
    clean_s = float(ev["effective_clean_duration_s"]) if ev.get("effective_clean_duration_s") is not None else None
    rejected_s = rejected_artifact_duration_s
    if rejected_s is None and duration_s is not None and clean_s is not None:
        diff = duration_s - clean_s
        if diff > 1e-6:
            rejected_s = diff
    coverage = _compute_coverage_ratio(duration_s, clean_s, explicit_coverage_ratio)

    resolved_input_status: SnapshotLevel = input_status or (
        "error" if not eff_channels else ("warning" if str(ev.get("quality_status", "valid")) not in {"valid", "completed", "ok"} else "ok")
    )
    selected_ref, sel_montage_id = normalize_reference_label(ev.get("selected_reference"))
    effective_ref, eff_montage_id = normalize_reference_label(ev.get("effective_reference") or ev.get("selected_reference"))
    resolved_montage_id = (
        selected_montage_id
        or (str(ev["montage_id"]) if ev.get("montage_id") else None)
        or sel_montage_id
        or eff_montage_id
    )
    source_sha256 = str(ev.get("source_sha256") or "").strip() or None
    recording_id = str(ev.get("recording_id") or "")

    checks = build_standard_quality_checks(
        effective_channels=eff_channels,
        excluded_channels=excl_channels,
        selected_reference=selected_ref,
        effective_reference=effective_ref,
        valid_coverage_ratio=coverage,
        effective_clean_duration_s=clean_s,
        signal_processing=signal_processing,
        pipeline_kind=pipeline_kind,
        warnings=warnings,
        extra_checks=extra_checks,
    )
    scope = dependency_scope or standard_preprocessing_scope()
    snapshot = AnalysisExecutionSnapshot(
        schema_version=EXECUTION_SNAPSHOT_SCHEMA_VERSION,
        overall_status=_compute_overall_status(checks, resolved_input_status),
        algorithm_id=str(ev.get("algorithm_id") or ""),
        algorithm_label=algorithm_label,
        algorithm_version=str(ev.get("algorithm_version") or ""),
        pipeline_kind=pipeline_kind,
        dependency_scope=scope,
        data_input=SnapshotDataInput(
            original_channel_count=orig_count,
            effective_channel_count=len(eff_channels),
            effective_channels=eff_channels,
            excluded_channels=excl_channels,
            selected_montage_id=resolved_montage_id,
            selected_reference=selected_ref,
            effective_reference=effective_ref,
            original_sfreq_hz=float(ev["original_sfreq_hz"]) if ev.get("original_sfreq_hz") else None,
            effective_sfreq_hz=float(ev["effective_sfreq_hz"]) if ev.get("effective_sfreq_hz") else None,
            input_unit=input_unit,
            input_status=resolved_input_status,
        ),
        time_window=SnapshotTimeWindow(
            requested_start_s=float(req_start) if req_start is not None else None,
            requested_end_s=float(req_end) if req_end is not None else None,
            effective_start_s=float(eff_start) if eff_start is not None else None,
            effective_end_s=float(eff_end) if eff_end is not None else None,
            duration_s=duration_s,
            effective_clean_duration_s=clean_s,
            rejected_artifact_duration_s=rejected_s,
            valid_coverage_ratio=coverage,
            effective_sample_count=int(ev["effective_sample_count"]) if ev.get("effective_sample_count") is not None else None,
            scope_kind=scope_kind,
        ),
        signal_processing=signal_processing,
        algorithm_params=tuple(algorithm_params),
        quality_checks=checks,
        reproducibility=SnapshotReproducibility(
            recording_key=anonymize_recording_key(recording_id, source_sha256),
            source_sha256=source_sha256,
            input_digest=str(ev.get("input_digest") or "").strip() or None,
            generated_at=generated_at if generated_at is not None else utc_now_iso(),
        ),
    )
    return snapshot.to_dict()


def build_run_execution_snapshot(
    run: Any,
    *,
    effective_evidence: Mapping[str, Any],
    welch: Mapping[str, Any] | None = None,
    frequency: Mapping[str, Any] | None = None,
    window_context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build execution snapshot for AnalysisRun and WindowPreview responses."""
    config = run.config if isinstance(getattr(run, "config", None), Mapping) else {}
    alg_id = str(config.get("algorithm_id") or getattr(run, "analysis_type", "") or "").strip()
    label = _RUN_ALGORITHM_LABELS.get(alg_id, alg_id or "离线分析")

    filters = getattr(run, "filters", None)
    filters_map = filters if isinstance(filters, Mapping) else {}
    bandpass = filters_map.get("filter_bandpass_hz") or filters_map.get("bandpass_hz")
    low_hz = float(bandpass[0]) if isinstance(bandpass, (list, tuple)) and len(bandpass) == 2 else (
        float(filters_map["low_hz"]) if filters_map.get("low_hz") is not None else None
    )
    high_hz = float(bandpass[1]) if isinstance(bandpass, (list, tuple)) and len(bandpass) == 2 else (
        float(filters_map["high_hz"]) if filters_map.get("high_hz") is not None else None
    )
    notch_hz = float(filters_map["notch_hz"]) if filters_map.get("notch_hz") is not None else None
    filter_phase = str(filters_map.get("filter_phase") or "zero_phase") if low_hz is not None else None

    prep_cfg = config.get("preprocessing") if isinstance(config.get("preprocessing"), Mapping) else (
        filters_map.get("preprocessing") if isinstance(filters_map.get("preprocessing"), Mapping) else {}
    )
    effective_prep = dict(prep_cfg)
    if alg_id == "stft":
        effective_prep["artifact_removal"] = {"method": "none", "applied": False}
    elif isinstance(effective_prep.get("artifact_removal"), Mapping):
        rem = dict(effective_prep["artifact_removal"])
        rem.setdefault("applied", str(rem.get("method") or "none").lower() != "none")
        if rem.get("excluded_components") is None and rem.get("ica_exclude_components") is not None:
            rem["excluded_components"] = rem.get("ica_exclude_components")
        effective_prep["artifact_removal"] = rem

    sig = extract_signal_processing(
        preprocessing=effective_prep,
        filter_low_hz=low_hz,
        filter_high_hz=high_hz,
        notch_hz=notch_hz,
        filter_phase=filter_phase,
        preprocessing_identity=str(effective_evidence.get("preprocessing_identity") or ""),
    )

    params: list[SnapshotParamItem] = []
    if welch:
        if welch.get("window") is not None:
            params.append(SnapshotParamItem("welch_window", "窗函数", str(welch["window"])))
        if welch.get("segment_s") is not None:
            params.append(SnapshotParamItem("welch_segment_s", "分段长度", f"{float(welch['segment_s']):g} s"))
        if welch.get("overlap_fraction") is not None:
            params.append(SnapshotParamItem("welch_overlap", "重叠率", f"{float(welch['overlap_fraction']) * 100:.0f}%"))
    if frequency and frequency.get("low_hz") is not None and frequency.get("high_hz") is not None:
        params.append(SnapshotParamItem("freq_range", "频率范围", f"{float(frequency['low_hz']):g}–{float(frequency['high_hz']):g} Hz"))
    if alg_id == "stft":
        window_cfg = getattr(run, "window", None)
        if isinstance(window_cfg, Mapping) and window_cfg.get("window_s") is not None:
            params.append(SnapshotParamItem("stft_window_s", "STFT 窗长", f"{float(window_cfg['window_s']):g} s"))
    if config.get("mode"):
        params.append(SnapshotParamItem("mode", "运行模式", "全段动态" if config["mode"] == "dynamic" else str(config["mode"])))

    ev = dict(effective_evidence)
    scope_kind: SnapshotScopeKind = "full_run" if config.get("mode") == "dynamic" else "window"
    extra_checks: list[SnapshotCheckItem] = []
    if window_context:
        scope_kind = "window"
        if window_context.get("window_start_s") is not None:
            ev["effective_start_s"] = float(window_context["window_start_s"])
        if window_context.get("window_end_s") is not None:
            ev["effective_end_s"] = float(window_context["window_end_s"])
        ev["effective_clean_duration_s"] = window_context.get("effective_clean_duration_s")
        if window_context.get("quality_status") and str(window_context["quality_status"]) != "valid":
            reasons = window_context.get("reason_codes") or ()
            extra_checks.append(SnapshotCheckItem(
                "window_quality",
                "warning",
                f"当前窗口状态：{window_context['quality_status']} ({', '.join(str(r) for r in reasons)})",
            ))

    unit = "µV²/Hz" if alg_id == "psd" else ("%" if alg_id == "rbp" else str(ev.get("unit") or ""))
    deterministic_ts = str(getattr(run, "completed_at", None) or getattr(run, "created_at", None) or "")
    return build_execution_snapshot(
        effective_evidence=ev,
        algorithm_label=label,
        signal_processing=sig,
        algorithm_params=params,
        pipeline_kind="standard_preprocessing",
        dependency_scope=stft_scope() if alg_id == "stft" else standard_preprocessing_scope(),
        input_unit=unit or "µV",
        scope_kind=scope_kind,
        selected_montage_id=str(config.get("montage_id") or "") or None,
        extra_checks=extra_checks,
        generated_at=deterministic_ts,
    )
