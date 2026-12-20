"""Resolve requested spectral windows and validate frozen official montage snapshots."""

from typing import Any

import numpy as np

from app.models.analysis_config import AnalysisConfigRequest
from app.models.run import RunCreateRequest
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.services.recordings.recording_channel_roles import scientific_channel_names


def resolve_official_montage_snapshot(
    recording: Any,
    montage_snapshot: dict[str, Any],
    channels: list[str] | tuple[str, ...],
) -> dict[str, Any]:
    catalogue = {str(item.get("id")): item for item in getattr(recording, "montage_catalogue", ())}
    profile = catalogue.get(str(montage_snapshot["id"]))
    if profile is None:
        raise ValueError("ANALYSIS_MONTAGE_NOT_IN_RECORDING: 所选导联配置不属于该记录的历史目录")
    if profile.get("available") is False:
        raise ValueError(
            f"ANALYSIS_MONTAGE_UNAVAILABLE: 所选导联不可用（{profile.get('unavailable_reason') or 'required_input_channel_disabled'}）"
        )
    if montage_snapshot.get("revision") != profile.get("revision") or montage_snapshot.get("fingerprint") != profile.get("fingerprint"):
        raise ValueError("ANALYSIS_MONTAGE_STALE: 所选导联配置版本或指纹与记录快照不一致")
    available_outputs = {str(item.get("id")): item for item in profile.get("outputs", []) if item.get("available", False)}
    requested_outputs = montage_snapshot.get("outputs") or []
    mapped_ids = [str(item.get("output", "")) for item in requested_outputs]
    mapped_roles = [str(item.get("role", "")) for item in requested_outputs]
    if (len(mapped_ids) != len(set(mapped_ids))
            or any(not role for role in mapped_roles)
            or set(mapped_ids) != {str(channel) for channel in channels}):
        raise ValueError("ANALYSIS_MONTAGE_MAPPING_MISMATCH: 导联角色映射与算法请求输入不一致")
    for output in requested_outputs:
        output_id = str(output.get("output", ""))
        if output_id not in available_outputs:
            raise ValueError("ANALYSIS_MONTAGE_OUTPUT_UNAVAILABLE: 所选导联输出不在历史目录中")
        if str(output.get("role", "")) != str(available_outputs[output_id].get("role", "")):
            raise ValueError("ANALYSIS_MONTAGE_MAPPING_MISMATCH: 导联角色映射与算法请求输入不一致")
    if any(channel.casefold() not in {name.casefold() for name in available_outputs} for channel in channels):
        raise ValueError("ANALYSIS_MONTAGE_ROLE_UNRESOLVED: 算法输入未解析到所选历史导联输出")
    return {
        **montage_snapshot,
        "snapshot_source": profile.get("snapshot_source", "acquisition"),
        "source_profile_id": profile.get("source_profile_id", profile["id"]),
        "source_mapping": profile.get("source_mapping", {}),
        "formulas": profile.get("formulas", []),
    }


def resolve_spectral_run_request(recordings, request: RunCreateRequest, recording: Any) -> dict[str, Any]:
    raw = dict(request.config)
    time = raw.get("time") or {}
    start = float(time.get("start_s", raw.get("start_s", 0.0)))
    end = float(time.get("end_s", start + float(raw.get("window_s", 30.0))))
    mode = "spectrogram" if request.analysis_type == "spectrogram" else str(raw.get("mode", "static"))
    channels = list(raw.get("channels") or scientific_channel_names(recordings, recording))
    config = AnalysisConfigRequest.model_validate({
        "mode": mode, "channels": channels, "time": {"start_s": start, "end_s": end},
        "dynamic_window_s": raw.get("dynamic_window_s", 10),
        "refresh_step_s": raw.get("refresh_step_s", 1),
        "custom_frequency_range": raw.get("custom_frequency_range"),
        "preprocessing": raw.get("preprocessing"),
    }).model_dump(mode="json")
    sfreq = float(recording.sfreq or 1.0)
    duration = float(recording.duration_s or 0.0)
    actual_start = max(0.0, min(start, duration))
    start_index = int(np.floor(actual_start * sfreq))
    stop_index = min(int(round(duration * sfreq)), start_index + int(round((end - start) * sfreq)))
    filters = {key: ANALYSIS_CONTRACT[key] for key in (
        "bandpass_type", "bandpass_prototype_order", "bandpass_hz",
        "notch_hz", "notch_quality_factor", "preprocessing_phase", "filter_form",
    )}
    if request.analysis_type == "spectrogram":
        from app.scientific.contracts.spectrogram import STFT_PREPROCESSING_VERSION, stft_context_s
        preproc = raw.get("preprocessing") if isinstance(raw.get("preprocessing"), dict) else None
        removal = preproc.get("artifact_removal") if isinstance(preproc, dict) and isinstance(preproc.get("artifact_removal"), dict) else {}
        removal_active = str(removal.get("method") or "none").strip().lower() not in {"", "none"}
        if removal_active:
            filters.update({
                "bandpass_hz": [1.0, 50.0],
                "preprocessing_version": STFT_PREPROCESSING_VERSION,
                "preprocessing_scope": "whole_recording_before_window_slice",
            })
        else:
            filters.update({
                "bandpass_hz": [1.0, 50.0],
                "preprocessing_version": STFT_PREPROCESSING_VERSION,
                "preprocessing_scope": "bounded_window_with_finite_context",
                "context_s": stft_context_s(1.0), "boundary_policy": "clamp_to_recording",
            })
    return {
        "config": config,
        "channels": channels,
        "requested_range": {"start_s": start, "end_s": end},
        "actual_range": {"start_s": actual_start, "end_s": actual_start + max(0, stop_index - start_index) / sfreq},
        "run_definition_id": request.definition_id,
        "run_definition_version": request.definition_version,
        "definition": {
            "kind": request.analysis_type,
            "contract": dict(ANALYSIS_CONTRACT),
            "spectrogram_contract": "spectrogram-v4-bounded-notch" if request.analysis_type == "spectrogram" else None,
        },
        "scientific_version": (
            "spectrogram-v4-bounded-notch"
            if request.analysis_type == "spectrogram"
            else str(ANALYSIS_CONTRACT["algorithm_version"])
        ),
        "window": {
            "segment_s": 4.0,
            "step_s": 1.0 if request.analysis_type == "spectrogram" else 2.0,
            "overlap": 0.0 if request.analysis_type == "spectrogram" else 0.5,
            "alignment": "window_center" if request.analysis_type == "spectrogram" else "range",
        },
        "filters": filters,
        "quality_rules": {
            "minimum_clean_ratio": ANALYSIS_CONTRACT["minimum_clean_epoch_ratio"],
            "artifact_peak_uv": ANALYSIS_CONTRACT["artifact_peak_uv"],
            "reasons": ["non_finite", "amplitude_threshold", "flatline", "clipping", "missing_samples"],
        },
        "enriched_montage": None,
    }
