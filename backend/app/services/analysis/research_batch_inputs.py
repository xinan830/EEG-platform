"""Freeze actual batch inputs and recheck them before retry and publication."""
import hashlib
import json

import math

from app.core.provenance import implementation_version
from app.core.recording_time import exceeds_duration
from app.models.comparison import ComparisonSideRequest
from app.scientific.contracts import SampleRange
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.services.recordings.recording_channel_roles import scientific_channel_names
from app.services.recordings.bad_channel_reader import predict_excluded_output_channels
from .comparison_inputs import resolve_comparison_channels
from .comparison_window_metrics import spectral_value


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def freeze_input(recordings, recipe, entry, metric):
    rec = recordings.require_recording(entry.recording_id)
    target = recordings.select_analysis_montage(rec, entry.montage_id) if entry.montage_id else rec
    prov = recordings.analysis_signal_provenance(target)
    start = recipe.window_start_s if entry.window_start_s is None else entry.window_start_s
    end = recipe.window_end_s if entry.window_end_s is None else entry.window_end_s
    if end <= start or exceeds_duration(0.0, end, target.duration_s):
        raise ValueError("窗口超出录音有效范围")
    names = list(scientific_channel_names(recordings, target))
    side = ComparisonSideRequest(
        recording_id=rec.id, montage_id=entry.montage_id or target.selected_montage_id or "raw",
        channel_names=names, selected_reference=recipe.selected_reference,
        start_s=start, end_s=end, band=recipe.band, low_hz=recipe.low_hz,
        high_hz=recipe.high_hz, notch_hz=recipe.notch_hz, preprocessing=recipe.preprocessing)
    if prov.get("formulas") or entry.montage_id or target.selected_montage_id:
        channels, _ = resolve_comparison_channels(recordings, rec, side, prov)
    else:
        if recipe.selected_reference != "REF":
            raise ValueError("未提供与参考方式匹配的导联快照")
        names = [n for n in names if canonical_channel_key(n) not in NON_CORTICAL_CHANNEL_KEYS]
        channels = list(predict_excluded_output_channels(names, recipe.preprocessing.bad_channels.to_spec(), prov))
        if not channels:
            raise ValueError("无有效 EEG 通道")
    side = side.model_copy(update={"channel_names": channels})
    sfreq = float(getattr(target, "sfreq", 0.0) or 0.0)
    sample_range = (
        SampleRange.from_seconds(start, end, sfreq).as_dict()
        if math.isfinite(sfreq) and sfreq > 0
        else None
    )
    identity = dict(source=rec.source_sha256 or rec.id, montage=prov.get("snapshot_sha256"),
                    roles=prov.get("channel_identity_sha256"), version=implementation_version(),
                    request=side.model_dump(mode="json"), metric=metric, recipe=recipe.model_dump(mode="json"),
                    sample_range=sample_range)
    if metric == "comparison_ab":
        if entry.comparison_start_s is None or entry.comparison_start_s < 0 or exceeds_duration(0.0, entry.comparison_start_s + (end - start), target.duration_s):
            raise ValueError("A/B 需要有效的同录音等长 B 窗起点")
        identity["comparison_start_s"] = entry.comparison_start_s
    return digest(identity), side, target


def spectral_rows(recordings, prep, state, entry, side, target, check):
    rows = []
    paired = state.metric == "comparison_ab"
    for metric in (("psd", "rbp") if paired else (state.metric,)):
        check()
        value, ev = spectral_value(recordings, prep, side, metric, target=target, check=check)
        unit = "uV^2/Hz" if metric == "psd" else "%"
        duration = min(ev["finite_samples"]) / ev["sfreq_hz"]
        if paired:
            start = entry.comparison_start_s
            other = side.model_copy(update={"start_s": start, "end_s": start + (side.end_s - side.start_s)})
            check()
            b, eb = spectral_value(recordings, prep, other, metric, target=target, check=check)
            if ev["grid_sha256"] != eb["grid_sha256"] or ev["channels"] != eb["channels"]:
                raise ValueError("A/B 频率格或有效通道不匹配")
            duration = min(duration, min(eb["finite_samples"]) / eb["sfreq_hz"])
            ev = dict(a=ev, b=eb, value_a=value, value_b=b)
            value = b - value
            unit = "pp" if metric == "rbp" else unit
        rows.append(dict(subject_key=state.subject_key, session_key=state.session_key,
            condition_label=state.condition_label, window_key=state.window_key,
            recording_anon_key=state.anonymous_recording_key, start_s=side.start_s, end_s=side.end_s,
            metric=f"comparison_ab_{metric}" if paired else metric, channel_or_edge="all_channels",
            band=side.band, value=value, unit=unit, status="succeeded", effective_duration_s=duration,
            missing_reason="", input_digest=state.input_digest, evidence=ev))
    return rows
