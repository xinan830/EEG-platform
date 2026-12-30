"""Shared extractors for signal-processing truth and uniform quality checks."""

from __future__ import annotations

from datetime import datetime, timezone
import ast
import json
import re
from typing import Any, Mapping, Sequence

from app.core.execution_snapshot_contract import (
    SnapshotCheckItem,
    SnapshotLevel,
    SnapshotPipelineMode,
    SnapshotSignalProcessing,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_REFERENCE_CODE_LABELS = {
    "average_reference_projection": "19 导平均参考投影 (CAR)",
    "algorithm_average_reference_cortical": "皮层平均参考 (CAR)",
    "selected_montage_reference": "当前分析导联参考",
}


def normalize_reference_label(raw_ref: Any) -> tuple[str, str | None]:
    """Convert raw reference dict or stringified Python/JSON dict into a short label + montage_id."""
    if raw_ref is None:
        return "", None
    parsed: Mapping[str, Any] | None = None
    if isinstance(raw_ref, Mapping):
        parsed = raw_ref
    else:
        text = str(raw_ref).strip()
        if not text:
            return "", None
        if text in _REFERENCE_CODE_LABELS:
            return _REFERENCE_CODE_LABELS[text], None
        if re.fullmatch(r"analysis-montage-[0-9a-f]{16,}", text, re.IGNORECASE):
            return "自定义分析导联", text
        if text.startswith("{") and text.endswith("}"):
            try:
                loaded = json.loads(text)
                if isinstance(loaded, Mapping):
                    parsed = loaded
            except (ValueError, TypeError):
                try:
                    loaded = ast.literal_eval(text)
                    if isinstance(loaded, Mapping):
                        parsed = loaded
                except (ValueError, SyntaxError, TypeError):
                    parsed = None
        if parsed is None:
            return text, None

    montage_obj = parsed.get("analysis_montage") if isinstance(parsed.get("analysis_montage"), Mapping) else parsed
    montage_id = str(montage_obj.get("id") or parsed.get("montage_id") or "").strip() or None
    explicit_name = str(
        montage_obj.get("display_name")
        or montage_obj.get("name")
        or parsed.get("montage_name")
        or parsed.get("label")
        or ""
    ).strip()
    if explicit_name:
        return explicit_name, montage_id

    formulas = montage_obj.get("formulas")
    formula_list = [item for item in (formulas if isinstance(formulas, (list, tuple)) else ()) if isinstance(item, Mapping)]
    neg_kinds = {
        str(item.get("negative_kind") or "").strip().lower()
        for item in formula_list
    }
    snapshot_source = str(montage_obj.get("snapshot_source") or parsed.get("snapshot_source") or "").strip().lower()
    if snapshot_source in {"import_user_confirmation", "import_reference_declaration"} or (montage_id and montage_id.startswith("confirm-common-")):
        return "原始导联（用户确认共同参考）", montage_id
    if "originalhardwarereference" in neg_kinds:
        return "原始硬件参考 (REF)", montage_id
    if "mean" in neg_kinds or "commonaverage" in neg_kinds or "average" in neg_kinds:
        return "平均参考 (AVG)", montage_id
    if "specifiedpair" in neg_kinds:
        return "双耳参考 (M1/M2)", montage_id
    if "channel" in neg_kinds:
        all_negs: set[str] = set()
        for item in formula_list:
            raw_labels = item.get("negative_labels")
            if isinstance(raw_labels, (list, tuple)):
                for lbl in raw_labels:
                    s = str(lbl).strip()
                    if s:
                        all_negs.add(s)
        upper_negs = {n.upper() for n in all_negs}
        if len(all_negs) == 1:
            single_neg = next(iter(all_negs))
            return f"单电极参考 ({single_neg})", montage_id
        if upper_negs and upper_negs.issubset({"M1", "M2", "A1", "A2"}):
            return "双耳参考 (M1/M2)", montage_id
        return "双极导联", montage_id
    if "bipolar" in neg_kinds:
        return "双极导联", montage_id
    if "linkedears" in neg_kinds:
        return "双耳参考 (M1/M2)", montage_id
    if montage_id and re.fullmatch(r"analysis-montage-[0-9a-f]{16,}", montage_id, re.IGNORECASE):
        return "自定义分析导联", montage_id
    return montage_id or str(parsed.get("mode") or "未指定"), montage_id


def anonymize_recording_key(recording_id: str, source_sha256: str | None) -> str:
    """Return a path-free, de-identified recording key."""
    sha = str(source_sha256 or "").strip().lower()
    if len(sha) >= 12 and re.fullmatch(r"[0-9a-f]+", sha):
        return f"rec_{sha[:12]}"
    raw = re.sub(r"[^a-zA-Z0-9_-]", "", str(recording_id or ""))
    return f"rec_{raw[:12]}" if raw else "rec_unknown"


def _fmt_hz(value: float | None) -> str:
    if value is None:
        return "—"
    rounded = round(float(value), 2)
    return f"{int(rounded)}" if rounded.is_integer() else f"{rounded:g}"


def _as_dict(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _as_str_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item).strip() for item in value if str(item).strip())


def _as_int_tuple(value: object) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    out: list[int] = []
    for item in value:
        try:
            out.append(int(item))
        except (TypeError, ValueError):
            continue
    return tuple(sorted(set(out)))


def _format_ic_list(indices: Sequence[int]) -> str:
    return "无" if not indices else ", ".join(f"IC{i:02d}" for i in indices)


def extract_signal_processing(
    *,
    preprocessing: Mapping[str, Any] | None = None,
    filter_low_hz: float | None = None,
    filter_high_hz: float | None = None,
    notch_hz: float | None = None,
    filter_phase: str | None = None,
    preprocessing_identity: str = "",
    artifact_rejected_duration_s: float | None = None,
    artifact_segment_count: int | None = None,
    pipeline_mode_override: SnapshotPipelineMode | None = None,
    applied_steps_override: Sequence[str] | None = None,
    bad_channel_policy_override: str | None = None,
    bad_channels_override: Sequence[str] | None = None,
    artifact_rejection_policy_override: str | None = None,
    artifact_removal_method_override: str | None = None,
    artifact_removal_applied_override: bool | None = None,
    artifact_removal_reason_override: str | None = None,
    ica_excluded_override: Sequence[int] | None = None,
    ica_confirmed_override: bool | None = None,
    ica_fingerprint_override: str | None = None,
) -> SnapshotSignalProcessing:
    """Project backend preprocessing evidence into a uniform signal-processing block."""
    prep = _as_dict(preprocessing)
    bad = _as_dict(prep.get("bad_channels"))
    art_rej = _as_dict(prep.get("artifact_rejection"))
    art_rem = _as_dict(prep.get("artifact_removal"))

    bad_channels = tuple(bad_channels_override) if bad_channels_override is not None else _as_str_tuple(bad.get("channels"))
    bad_policy = str(bad_channel_policy_override or bad.get("policy") or "none").strip().lower()
    if bad_policy == "none" and not bad_channels:
        bad_channels = ()

    rej_policy = str(artifact_rejection_policy_override or art_rej.get("policy") or "none").strip().lower()
    seg_count = artifact_segment_count
    if seg_count is None and art_rej.get("segment_count") is not None:
        try:
            seg_count = int(art_rej["segment_count"])
        except (TypeError, ValueError):
            seg_count = None

    rem_method = str(artifact_removal_method_override or art_rem.get("method") or "none").strip().lower()
    if artifact_removal_applied_override is not None:
        rem_applied = bool(artifact_removal_applied_override)
    elif "applied" in art_rem:
        rem_applied = bool(art_rem.get("applied"))
    else:
        rem_applied = rem_method != "none"
    rem_reason = artifact_removal_reason_override
    if rem_reason is None and art_rem.get("status"):
        status_text = str(art_rem["status"]).strip()
        if status_text and not rem_applied and rem_method != "none":
            rem_reason = status_text

    raw_ics = art_rem.get("excluded_components")
    if raw_ics is None:
        raw_ics = art_rem.get("ica_exclude_components")
    ica_excluded = (
        tuple(sorted(set(int(i) for i in ica_excluded_override)))
        if ica_excluded_override is not None
        else _as_int_tuple(raw_ics)
    )
    ica_fp = ica_fingerprint_override or (str(art_rem.get("ica_fit_fingerprint") or "").strip() or None)
    ica_confirmed = ica_confirmed_override
    if ica_confirmed is None and rem_method == "ica_infomax":
        ica_confirmed = bool(rem_applied and ica_fp)

    sci_enabled = (
        (bad_policy != "none" and len(bad_channels) > 0)
        or (rej_policy != "none")
        or (rem_method != "none" and rem_applied)
    )
    if pipeline_mode_override is not None:
        pipeline_mode = pipeline_mode_override
        preprocessing_enabled = pipeline_mode != "raw_or_filter_only"
    else:
        pipeline_mode = "scientific_preprocessing" if sci_enabled else "raw_or_filter_only"
        preprocessing_enabled = sci_enabled

    if applied_steps_override is not None:
        steps = tuple(str(step) for step in applied_steps_override if str(step).strip())
    else:
        built: list[str] = []
        if not sci_enabled:
            built.append("未开启离线科学预处理")
        if filter_low_hz is not None and filter_high_hz is not None:
            phase_label = "零相位" if filter_phase == "zero_phase" else (filter_phase or "")
            phase_suffix = f" ({phase_label})" if phase_label else ""
            built.append(f"带通滤波 {_fmt_hz(filter_low_hz)}–{_fmt_hz(filter_high_hz)} Hz{phase_suffix}")
        if notch_hz is not None:
            built.append(f"{_fmt_hz(notch_hz)} Hz 陷波")
        if bad_policy == "interpolate" and bad_channels:
            built.append(f"坏导插值 ({', '.join(bad_channels)})")
        elif bad_policy == "exclude" and bad_channels:
            built.append(f"坏导排除 ({', '.join(bad_channels)})")
        if rej_policy == "reject":
            dur = f" {artifact_rejected_duration_s:.1f} s" if artifact_rejected_duration_s is not None else ""
            built.append(f"坏段剔除{dur}")
        elif rej_policy == "annotate":
            built.append("坏段标注（保留样本）")
        if rem_method == "ica_infomax" and rem_applied:
            built.append(f"ICA 去伪迹 (剔除 {_format_ic_list(ica_excluded)})")
        elif rem_method == "ssp_eog" and rem_applied:
            built.append("SSP 去眼电")
        elif rem_method == "eog_regression" and rem_applied:
            built.append("EOG 回归去眼电")
        elif rem_method != "none" and not rem_applied:
            reason_suffix = f" ({rem_reason})" if rem_reason else ""
            built.append(f"去伪迹未应用{reason_suffix}")
        steps = tuple(built)

    return SnapshotSignalProcessing(
        preprocessing_enabled=preprocessing_enabled,
        pipeline_mode=pipeline_mode,
        applied_steps=steps,
        filter_low_hz=filter_low_hz,
        filter_high_hz=filter_high_hz,
        notch_hz=notch_hz,
        filter_phase=filter_phase,
        bad_channel_policy=bad_policy,
        bad_channels=bad_channels,
        artifact_rejection_policy=rej_policy,
        artifact_rejected_duration_s=artifact_rejected_duration_s,
        artifact_segment_count=seg_count,
        artifact_removal_method=rem_method,
        artifact_removal_applied=rem_applied,
        artifact_removal_reason=rem_reason,
        ica_excluded_components=ica_excluded,
        ica_confirmed=ica_confirmed,
        ica_fit_fingerprint=ica_fp,
        preprocessing_identity=str(preprocessing_identity or ""),
    )


def build_standard_quality_checks(
    *,
    effective_channels: Sequence[str],
    excluded_channels: Sequence[str],
    selected_reference: str,
    effective_reference: str,
    valid_coverage_ratio: float | None,
    effective_clean_duration_s: float | None,
    signal_processing: SnapshotSignalProcessing,
    pipeline_kind: str,
    warnings: Sequence[str] = (),
    extra_checks: Sequence[SnapshotCheckItem] = (),
) -> tuple[SnapshotCheckItem, ...]:
    """Build uniform ok/warning/error self-check rows without duplicating messages."""
    checks: list[SnapshotCheckItem] = []

    if not effective_channels:
        checks.append(SnapshotCheckItem("channels_empty", "error", "未检测到可用计算通道"))
    elif excluded_channels:
        checks.append(SnapshotCheckItem(
            "channels_excluded",
            "warning",
            f"有效 {len(effective_channels)} 导，已排除 {len(excluded_channels)} 导",
        ))
    else:
        checks.append(SnapshotCheckItem("channels_ok", "ok", f"通道身份检查通过（{len(effective_channels)} 导）"))

    if pipeline_kind == "solver_rereferenced":
        checks.append(SnapshotCheckItem(
            "reference_solver",
            "ok",
            f"用户参考 {selected_reference or '未指定'} · 求解器内部参考 {effective_reference or 'CAR'}",
        ))
    elif pipeline_kind == "independent_fixed_pipeline":
        checks.append(SnapshotCheckItem(
            "reference_independent",
            "ok",
            f"模型内部固定参考：{effective_reference or '固定管线'}（不受前端显示导联影响）",
        ))
    else:
        checks.append(SnapshotCheckItem(
            "reference_ok",
            "ok",
            f"参考导联：{effective_reference or selected_reference or '未指定'}",
        ))

    if valid_coverage_ratio is not None:
        pct = valid_coverage_ratio * 100.0
        if (effective_clean_duration_s is not None and effective_clean_duration_s <= 0) or pct <= 0:
            checks.append(SnapshotCheckItem("coverage_zero", "error", "当前区间无有效可用数据"))
        elif pct < 50.0:
            checks.append(SnapshotCheckItem("coverage_low", "error", f"有效数据覆盖率过低：{pct:.1f}%"))
        elif pct < 80.0:
            checks.append(SnapshotCheckItem("coverage_partial", "warning", f"有效数据覆盖率偏低：{pct:.1f}%"))
        else:
            checks.append(SnapshotCheckItem("coverage_ok", "ok", f"有效数据覆盖率 {pct:.1f}%"))

    if signal_processing.bad_channel_policy == "interpolate" and signal_processing.bad_channels:
        checks.append(SnapshotCheckItem(
            "bad_channel_interpolated",
            "warning",
            f"已执行坏导插值：{', '.join(signal_processing.bad_channels)}",
        ))
    elif signal_processing.bad_channel_policy == "exclude" and signal_processing.bad_channels:
        checks.append(SnapshotCheckItem(
            "bad_channel_excluded",
            "warning",
            f"已排除坏导：{', '.join(signal_processing.bad_channels)}",
        ))

    if signal_processing.artifact_rejection_policy == "reject":
        dur = signal_processing.artifact_rejected_duration_s
        msg = f"已剔除坏段 {dur:.1f} s" if dur is not None and dur > 0 else "已启用坏段剔除（当前区间无坏段）"
        level: SnapshotLevel = "warning" if dur is not None and dur > 0 else "ok"
        checks.append(SnapshotCheckItem("artifact_rejection", level, msg))
    elif signal_processing.artifact_rejection_policy == "annotate":
        checks.append(SnapshotCheckItem("artifact_annotation", "warning", "已标注坏段（样本未剔除）"))

    if signal_processing.artifact_removal_method == "ica_infomax":
        if signal_processing.artifact_removal_applied:
            checks.append(SnapshotCheckItem(
                "ica_applied",
                "ok",
                f"ICA 已人工确认并应用（剔除 {_format_ic_list(signal_processing.ica_excluded_components)}）",
            ))
        else:
            reason = f"：{signal_processing.artifact_removal_reason}" if signal_processing.artifact_removal_reason else ""
            checks.append(SnapshotCheckItem("ica_not_applied", "warning", f"ICA 未实际应用{reason}"))
    elif signal_processing.artifact_removal_method in {"ssp_eog", "eog_regression"}:
        if signal_processing.artifact_removal_applied:
            label = "SSP 去眼电" if signal_processing.artifact_removal_method == "ssp_eog" else "EOG 回归"
            checks.append(SnapshotCheckItem("artifact_removal_applied", "ok", f"已应用 {label}"))
        else:
            checks.append(SnapshotCheckItem("artifact_removal_skipped", "warning", "去伪迹策略未实际应用"))

    seen_messages = {item.message for item in checks}
    for item in extra_checks:
        if item.message and item.message not in seen_messages:
            checks.append(item)
            seen_messages.add(item.message)
    for idx, text in enumerate(warnings):
        msg = str(text or "").strip()
        if msg and msg not in seen_messages:
            checks.append(SnapshotCheckItem(f"backend_warning_{idx}", "warning", msg))
            seen_messages.add(msg)

    return tuple(checks)
