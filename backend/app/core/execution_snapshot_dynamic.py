"""Execution snapshot builder for on-demand dynamic window responses.

Pure app.core module: zero imports from app.scientific or app.services.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from app.core.execution_snapshot_builder import build_execution_snapshot
from app.core.execution_snapshot_contract import (
    SnapshotCheckItem,
    SnapshotParamItem,
    standard_preprocessing_scope,
    stft_scope,
)
from app.core.execution_snapshot_extractors import extract_signal_processing, normalize_reference_label

_DYNAMIC_ALGORITHM_LABELS = {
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
    "fatigue_index": "疲劳指数",
    "meditation_feedback": "冥想反馈",
    "cortical_hai": "1/f · HAI 指数",
}


def _as_dict(value: object) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _parse_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw or not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
        return dict(parsed) if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _extract_filter_values(
    evidence: Mapping[str, Any],
    provenance: Mapping[str, Any],
    config: Mapping[str, Any],
) -> tuple[float | None, float | None, float | None, str | None]:
    filt = (
        _as_dict(evidence.get("filter_contract"))
        or _as_dict(provenance.get("filter"))
        or _as_dict(config.get("filters"))
        or _as_dict(config.get("filter"))
    )
    bandpass = filt.get("filter_bandpass_hz") or filt.get("bandpass_hz") or filt.get("filter_hz")
    low_hz = None
    high_hz = None
    if isinstance(bandpass, (list, tuple)) and len(bandpass) == 2:
        try:
            low_hz, high_hz = float(bandpass[0]), float(bandpass[1])
        except (TypeError, ValueError):
            low_hz = high_hz = None
    if low_hz is None and filt.get("low_hz") is not None:
        try:
            low_hz = float(filt["low_hz"])
        except (TypeError, ValueError):
            low_hz = None
    if high_hz is None and filt.get("high_hz") is not None:
        try:
            high_hz = float(filt["high_hz"])
        except (TypeError, ValueError):
            high_hz = None
    notch_hz = None
    raw_notch = filt.get("notch_hz")
    if raw_notch is not None:
        try:
            notch_hz = float(raw_notch)
        except (TypeError, ValueError):
            notch_hz = None
    phase = str(filt.get("filter_phase") or "zero_phase") if low_hz is not None else None
    return low_hz, high_hz, notch_hz, phase


def _extract_channels(
    evidence: Mapping[str, Any],
    provenance: Mapping[str, Any],
    config: Mapping[str, Any],
) -> list[str]:
    for source in (evidence, provenance, config):
        raw = source.get("channel_order") or source.get("channels")
        if isinstance(raw, (list, tuple)) and raw:
            return [str(item) for item in raw if str(item).strip()]
    single = evidence.get("channel") or provenance.get("channel") or config.get("channel")
    if single is not None and str(single).strip():
        return [str(single).strip()]
    return []


def _extract_sfreq_hz(
    evidence: Mapping[str, Any],
    provenance: Mapping[str, Any],
    window: Any,
) -> float | None:
    for candidate in (
        evidence.get("sfreq_hz"),
        _as_dict(provenance.get("sample_coordinate")).get("sfreq_hz"),
        provenance.get("sfreq_hz"),
    ):
        if candidate is not None:
            try:
                val = float(candidate)
                if val > 0:
                    return val
            except (TypeError, ValueError):
                pass
    try:
        dt = float(window.end_s) - float(window.start_s)
        ds = int(window.end_sample) - int(window.start_sample)
        if dt > 0 and ds > 0:
            return round(ds / dt, 4)
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def build_dynamic_window_execution_snapshot(
    *,
    plan: Any,
    window: Any,
    scientific_configuration_json: str | None,
    result: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Assemble execution-snapshot-v1 for an on-demand dynamic window response."""
    identity = plan.session_identity
    alg_id = str(getattr(identity, "algorithm_id", "") or "").strip()
    label = _DYNAMIC_ALGORITHM_LABELS.get(alg_id, alg_id or "动态窗口分析")

    config = _parse_json_dict(scientific_configuration_json)
    res_map = _as_dict(result)
    evidence = _as_dict(res_map.get("evidence"))
    provenance = _as_dict(res_map.get("provenance"))

    channels = _extract_channels(evidence, provenance, config)
    reference_raw = (
        evidence.get("analysis_reference")
        or provenance.get("analysis_reference")
        or config.get("reference")
    )
    reference, _ = normalize_reference_label(reference_raw)
    sfreq = _extract_sfreq_hz(evidence, provenance, window)
    low_hz, high_hz, notch_hz, filter_phase = _extract_filter_values(evidence, provenance, config)

    prep_cfg = _as_dict(config.get("preprocessing") or provenance.get("preprocessing"))
    if alg_id == "stft":
        prep_cfg["artifact_removal"] = {"method": "none", "applied": False}

    sig = extract_signal_processing(
        preprocessing=prep_cfg,
        filter_low_hz=low_hz,
        filter_high_hz=high_hz,
        notch_hz=notch_hz,
        filter_phase=filter_phase,
        preprocessing_identity=str(getattr(identity, "configuration_sha256", "") or ""),
    )

    params: list[SnapshotParamItem] = []
    welch = _as_dict(evidence.get("welch_contract") or provenance.get("welch"))
    if welch.get("welch_window") or welch.get("window"):
        params.append(SnapshotParamItem("welch_window", "窗函数", str(welch.get("welch_window") or welch.get("window"))))
    if welch.get("welch_segment_s") or welch.get("segment_s"):
        seg = float(welch.get("welch_segment_s") or welch.get("segment_s"))
        params.append(SnapshotParamItem("welch_segment_s", "分段长度", f"{seg:g} s"))
    if welch.get("welch_segment_overlap") is not None or welch.get("overlap_fraction") is not None:
        ov = float(welch.get("welch_segment_overlap") if welch.get("welch_segment_overlap") is not None else welch.get("overlap_fraction"))
        params.append(SnapshotParamItem("welch_overlap", "重叠率", f"{ov * 100:.0f}%"))
    freqs = evidence.get("frequencies_hz")
    if isinstance(freqs, (list, tuple)) and freqs:
        try:
            params.append(SnapshotParamItem("freq_range", "频率范围", f"{float(freqs[0]):g}–{float(freqs[-1]):g} Hz"))
        except (TypeError, ValueError):
            pass
    params.append(SnapshotParamItem("mode", "运行模式", "按需动态窗口"))

    extra_checks: list[SnapshotCheckItem] = []
    failure = _as_dict(res_map.get("failure") or getattr(window, "failure", None))
    if failure.get("message"):
        extra_checks.append(SnapshotCheckItem("window_failure", "error", str(failure["message"])))

    start_s = float(getattr(window, "start_s", 0.0))
    end_s = float(getattr(window, "end_s", start_s))
    unit = "µV²/Hz" if alg_id == "psd" else ("%" if alg_id == "rbp" else "µV")
    quality_str = str(res_map.get("quality") or getattr(window, "quality", None) or getattr(window, "state", "valid"))
    normalized_quality = "valid" if quality_str in {"ready", "valid", "complete", "Complete", "ok"} else quality_str

    return build_execution_snapshot(
        effective_evidence={
            "recording_id": str(getattr(identity, "recording_id", "") or ""),
            "source_sha256": str(getattr(identity, "source_sha256", "") or "") or None,
            "algorithm_id": alg_id,
            "algorithm_version": str(getattr(identity, "scientific_version", "") or ""),
            "requested_start_s": start_s,
            "requested_end_s": end_s,
            "effective_start_s": start_s,
            "effective_end_s": end_s,
            "effective_clean_duration_s": evidence.get("effective_clean_duration_s"),
            "original_sfreq_hz": sfreq,
            "effective_sfreq_hz": sfreq,
            "effective_channels": channels,
            "excluded_channels": [],
            "selected_reference": reference,
            "effective_reference": reference,
            "preprocessing_identity": str(getattr(identity, "configuration_sha256", "") or ""),
            "input_digest": str(getattr(identity, "configuration_sha256", "") or "") or None,
            "quality_status": normalized_quality,
        },
        algorithm_label=label,
        signal_processing=sig,
        algorithm_params=params,
        pipeline_kind="standard_preprocessing",
        dependency_scope=stft_scope() if alg_id == "stft" else standard_preprocessing_scope(),
        input_unit=unit,
        scope_kind="window",
        selected_montage_id=str(config.get("montage_id") or "") or None,
        extra_checks=extra_checks,
        generated_at=str(
            getattr(window, "completed_at", None)
            or getattr(window, "updated_at", None)
            or getattr(window, "created_at", None)
            or ""
        ),
    )
