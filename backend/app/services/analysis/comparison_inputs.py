"""Resolve comparison-specific analysis inputs without silent substitutions."""
import hashlib

import numpy as np

from app.models.connectivity import ConnectivityWindowRequest
from app.models.specparam_panel import SpecparamAnalyzeRequest
from app.models.source_localization import SourceLocalizationRequest
from app.scientific.contracts import SampleRange
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.scientific.primitives import (
    DEFAULT_SPECTRAL_GATEWAY, MIN_CORTICAL_CHANNELS, NON_CORTICAL_CHANNEL_KEYS,
    canonical_channel_key, canonicalize_template_sensor_name,
)
from app.services.recordings.bad_channel_reader import predict_excluded_output_channels
from app.services.recordings.recording_channel_roles import source_channel_identities
from .envelope_execution import EnvelopeAnalysisExecutionControl
from .shared_spectrum import shared_spectrum
from .montage_formula_validation import index_montage_formulas, validate_common_reference_group
from app.scientific.contracts.source_bands import SOURCE_LOCALIZATION_BAND_PRESETS
from app.scientific.primitives import build_window_artifact_mask


def resolve_comparison_channels(recordings, rec, side, provenance):
    roles = source_channel_identities(recordings.storage_dir, rec)
    auxiliary = {canonical_channel_key(n) for n, (kind, _) in roles.items()
                 if kind != "eeg"} | NON_CORTICAL_CHANNEL_KEYS
    formulas, duplicates = index_montage_formulas(provenance)
    pool = {canonical_channel_key(f["positive"]) for f in formulas.values()
            if f.get("positive") and canonical_channel_key(f["positive"]) not in auxiliary}
    requested = [n for n in side.channel_names if canonical_channel_key(n) not in auxiliary]
    if not requested:
        raise ValueError("未选择有效脑电通道")
    reference = validate_common_reference_group(
        requested, formulas, duplicates, side.selected_reference, reference_pool=pool)
    bad = side.preprocessing.bad_channels.to_spec()
    remaining = {n.strip().casefold() for n in predict_excluded_output_channels(requested, bad, provenance)}
    channels = [n for n in requested if n.strip().casefold() in remaining]
    if not channels:
        raise ValueError("剔除坏道后无有效脑电通道")
    return channels, reference


def metric_request(metric, side):
    shared = dict(start_s=side.start_s, montage_id=side.montage_id,
                  preprocessing=side.preprocessing, notch_hz=side.notch_hz)
    if metric == "source_localization":
        if side.band == "custom":
            lo, hi = side.custom_low_hz, side.custom_high_hz
        elif side.band in SOURCE_LOCALIZATION_BAND_PRESETS:
            lo, hi, _ = SOURCE_LOCALIZATION_BAND_PRESETS[side.band]
        else:
            raise ValueError("源定位需明确支持的频段，不能将 Gamma 替换为低 Gamma")
        return SourceLocalizationRequest(**shared, end_s=side.end_s, selected_reference=side.selected_reference,
                                         channel_names=side.channel_names, frequency_band=side.band,
                                         low_hz=lo, high_hz=hi, summary_mode="rms")
    shared.update(window_s=side.end_s-side.start_s, low_hz=side.low_hz, high_hz=side.high_hz)
    if metric == "connectivity":
        if side.band not in ("delta", "theta", "alpha", "beta", "gamma"):
            raise ValueError("功能连接不支持该频段，请明确选择频段")
        return ConnectivityWindowRequest(**shared, metric=side.connectivity_metric, band=side.band)
    if metric == "specparam":
        shared.update(low_hz=1.0, high_hz=50.0, notch_hz=side.notch_hz)
        return SpecparamAnalyzeRequest(**shared, aperiodic_mode=side.specparam_mode,
                                       freq_min_hz=side.specparam_freq_min_hz,
                                       freq_max_hz=side.specparam_freq_max_hz, max_n_peaks=side.specparam_max_peaks)



def metric_reasons(metric, a, b, aligned_status):
    if metric == "connectivity" and min(len(a.channel_names), len(b.channel_names)) < 2:
        return ["功能连接至少需要两个有效电极"]
    if metric == "source_localization":
        for side in (a, b):
            sites = {canonicalize_template_sensor_name(c) for c in side.channel_names}
            if len(sites - {None}) != MIN_CORTICAL_CHANNELS:
                return [f"模板源定位需要 {MIN_CORTICAL_CHANNELS} 个有效标准皮层电极"]
    if aligned_status == "warning" and metric in ("connectivity", "source_localization"):
        return ["网络及源定位要求完整一致的电极集合"]
    if metric in ("connectivity", "source_localization"):
        if (a.band, a.custom_low_hz, a.custom_high_hz) != (b.band, b.custom_low_hz, b.custom_high_hz):
            return ["两侧分析频段不一致"]
    if metric == "connectivity" and a.connectivity_metric != b.connectivity_metric:
        return ["两侧连接指标不同，不能相减"]
    if metric == "specparam" and any(getattr(a,k) != getattr(b,k) for k in (
        "specparam_freq_min_hz","specparam_freq_max_hz","specparam_mode","specparam_max_peaks")):
        return ["两侧拟合模式、范围或峰数不同"]
    try:
        for side in (a,b):
            metric_request(metric, side)
    except ValueError as exc:
        return [str(exc).split(" [type=")[0][:250]]
    return []


def selected_indices(actual, requested):
    lookup = {}
    for i, name in enumerate(actual):
        lookup.setdefault(name.strip().casefold(), []).append(i)
    indices = []
    for name in requested:
        matches = lookup.get(name.strip().casefold(), [])
        if len(matches) != 1:
            raise ValueError(f"冻结通道缺失或不唯一：{name}")
        indices.append(matches[0])
    return indices


def welch(recordings, prep, side, *, target=None, check=None):
    target = target if target is not None else recordings.select_analysis_montage(recordings.require_recording(side.recording_id), side.montage_id)
    spec = OfflinePreprocessingSpec(
        ScientificFilterSpec(side.low_hz, side.high_hz, side.notch_hz, scope="contiguous_clean_segments"),
        *side.preprocessing.to_specs())
    prepared = prep.prepare_continuous(target, low_hz=side.low_hz, high_hz=side.high_hz,
                                       notch_hz=side.notch_hz, preprocessing_spec=spec,
                                       execution_context=EnvelopeAnalysisExecutionControl(check) if check else None)
    rate = float(prepared.sfreq)
    sample_range = SampleRange.from_seconds(side.start_s, side.end_s, rate)
    start, stop = sample_range.start_sample, sample_range.end_sample
    if stop > len(prepared.data) or stop <= start:
        raise ValueError("有效样本范围与冻结窗口不匹配")
    indices = selected_indices(prepared.channel_names, side.channel_names)
    labels = [prepared.channel_names[i] for i in indices]
    # Advanced indexing already creates an independent channel selection for masking.
    data = prepared.data[start:stop, indices]
    if spec.artifact_rejection.policy == "reject":
        for col, name in enumerate(labels):
            mask = build_window_artifact_mask(prepared.artifact_intervals, [name], start, len(data))
            data[mask, col] = np.nan
    finite = np.isfinite(data)
    mask_sha = hashlib.sha256(finite.tobytes()).hexdigest()
    est = shared_spectrum(
        DEFAULT_SPECTRAL_GATEWAY, data, rate, preprocessing=prep, quality_policy="per_channel_annotation",
        low_hz=side.low_hz, high_hz=side.high_hz, channel_names=labels,
        source_array=prepared.data, window_start_sample=start, check=check,
        mask_key=mask_sha if spec.artifact_rejection.policy == "reject" else None,
    )
    if getattr(est,"gate_failed",None) or est.freqs.size < 2 or est.psd.size == 0:
        raise ValueError("有效 Welch 分段不足")
    evidence = dict(filter_hz=[side.low_hz,side.high_hz],notch_hz=side.notch_hz,start_sample=start, end_sample=stop, channels=labels, sfreq_hz=rate,
                    finite_samples=finite.sum(axis=0).tolist(),
                    mask_sha256=mask_sha,
                    preprocessing_id=str(getattr(getattr(prepared,"contract",None),"identity","")))
    return est.freqs, est.psd.T * 1e12, labels, evidence


def selected_network(response, side):
    wanted = {canonical_channel_key(name) for name in side.channel_names}
    idx = [i for i,c in enumerate(response.channels) if canonical_channel_key(c) in wanted]
    if len(idx) < 2 or len(idx) != len(wanted) or {canonical_channel_key(response.channels[i]) for i in idx} != wanted:
        raise ValueError("实际连接电极与冻结的有效通道集合不一致")
    return np.asarray(response.matrix)[np.ix_(idx,idx)], [response.channels[i] for i in idx]


def spectral_side(side, metric):
    """RBP always uses the full five-band denominator, including Gamma."""
    return side.model_copy(update={"low_hz": 1.0, "high_hz": 50.0}) if metric == "rbp" else side
