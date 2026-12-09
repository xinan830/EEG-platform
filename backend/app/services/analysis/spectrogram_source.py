"""Bounded spectrogram source preparation and service response assembly."""

from typing import Any

import numpy as np

from app.models.recording import RecordingSummary
from app.scientific.contracts.types import SampleRange
from app.scientific.contracts.spectrogram import (
    SPECTROGRAM_VERSION, STFT_DB_UNIT, STFT_PREPROCESSING_VERSION, density_uv_to_db, stft_context_s,
)
from app.scientific.primitives import ScientificSpectralGateway
from app.scientific.quality import SpectralQualityGateError
from app.services.analysis.analysis_input_validation import validate_recording_analysis_input


FREQUENCY_BANDS = {
    "delta": (1.0, 4.0), "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0), "beta": (13.0, 30.0),
}


def _prepare_continuous_spectrogram_window(
    offline_prep: Any,
    recording: RecordingSummary,
    *,
    start_s: float,
    window_s: float,
    channels: list[str] | None,
    low_hz: float,
    high_hz: float,
    output_high: float,
    notch_hz: float | None,
    execution_context: Any,
    norm_bad: Any,
    norm_art: Any,
    norm_rem: Any,
) -> tuple[np.ndarray, float, list[str], int, int, dict[str, object]]:
    from app.scientific.artifact_removal_validity import project_application_validity

    cached = offline_prep.prepare_continuous(
        recording,
        low_hz=float(low_hz),
        high_hz=float(high_hz),
        notch_hz=notch_hz,
        execution_context=execution_context,
        channels=None,
        bad_channel_spec=norm_bad if norm_bad.is_active else None,
        artifact_rejection_spec=norm_art if norm_art.is_active else None,
        artifact_removal_spec=norm_rem,
    )
    sfreq = float(cached.sfreq)
    all_names = list(cached.channel_names)
    available = {name.casefold(): name for name in all_names}
    requested_names = all_names if channels is None else [available.get(item.casefold()) for item in channels]
    if any(item is None for item in requested_names):
        raise ValueError("时频分析请求包含不存在或已排除的通道")
    ordered_names = [item for item in requested_names if item is not None]
    if not ordered_names:
        raise ValueError("时频分析至少需要一个通道")
    validate_recording_analysis_input(
        len(cached.data) / sfreq, sfreq, all_names,
        float(start_s), float(start_s + window_s), ordered_names,
        frequency_range=(float(low_hz), max(float(high_hz), output_high)),
    )
    if notch_hz is not None and notch_hz >= sfreq / 2:
        raise ValueError("陷波频率必须低于奈奎斯特频率")
    sample_range = SampleRange.from_seconds(float(start_s), float(start_s + window_s), sfreq)
    start_index = sample_range.start_sample
    stop_index = min(len(cached.data), sample_range.end_sample)
    if stop_index - start_index < int(round(4.0 * sfreq)):
        raise ValueError("频谱分析窗口至少需要 4 秒")
    indexes = [all_names.index(item) for item in ordered_names]
    window_data = (
        cached.data[start_index:stop_index, :]
        if indexes == list(range(len(all_names)))
        else cached.data[start_index:stop_index, :][:, indexes]
    )
    artifact_rejection_ev: dict[str, object] | None = None
    if norm_art.is_active:
        total_samples = int(len(cached.data))
        rejected_mask = np.zeros(total_samples, dtype=bool)
        for seg in cached.artifact_intervals:
            s = max(0, int(seg.start_sample))
            e = min(total_samples, int(seg.end_sample))
            if e > s:
                rejected_mask[s:e] = True
        rejected_samples = int(np.count_nonzero(rejected_mask))
        clean_ratio = 1.0 if total_samples == 0 else round(float(1.0 - rejected_samples / total_samples), 6)
        artifact_rejection_ev = {
            **norm_art.to_evidence(),
            "detected_interval_count": len(cached.artifact_intervals),
            "rejected_sample_count": rejected_samples,
            "clean_ratio": clean_ratio,
            "segments": [seg.to_dict(sfreq) for seg in cached.artifact_intervals],
        }
    removal_ev: dict[str, object] | None = None
    if cached.artifact_removal_evidence is not None:
        removal_ev = {
            **cached.artifact_removal_evidence,
            "application_validity": project_application_validity(
                cached.artifact_removal_evidence.get("application_validity"),
                start_index, stop_index, ordered_names,
            ),
        }
    evidence: dict[str, object] = {
        "scope": "whole_recording_before_window_slice",
        "algorithm_version": STFT_PREPROCESSING_VERSION,
        "filter_phase": "zero_phase",
        "unit": "V",
        "channel_order": list(ordered_names),
        "target_range_samples": {"start": start_index, "end": stop_index},
        "bad_channels": norm_bad.to_evidence() if norm_bad.is_active else None,
        "artifact_rejection": artifact_rejection_ev,
        "artifact_removal": removal_ev,
    }
    return window_data, sfreq, ordered_names, start_index, stop_index, evidence


def load_spectrogram(
    recordings: Any,
    gateway: ScientificSpectralGateway,
    recording: RecordingSummary,
    start_s: float = 0.0,
    window_s: float = 30.0,
    channels: list[str] | None = None,
    *,
    low_hz: float = 1.0,
    high_hz: float = 50.0,
    notch_hz: float | None = 50.0,
    output_low_hz: float | None = None,
    output_high_hz: float | None = None,
    execution_context: Any = None,
    bad_channel_spec: Any = None,
    artifact_rejection_spec: Any = None,
    artifact_removal_spec: Any = None,
    offline_preprocessing: Any = None,
) -> dict[str, object]:
    """Prepare only target plus context; output density is uV²/Hz."""
    from app.scientific.contracts.preprocessing import (
        ArtifactRejectionSpec,
        ArtifactRemovalSpec,
        BadChannelSpec,
        OfflinePreprocessingSpec,
        ScientificFilterSpec,
    )

    output_low = float(output_low_hz if output_low_hz is not None else low_hz)
    output_high = float(output_high_hz if output_high_hz is not None else high_hz)
    context_s = stft_context_s(float(low_hz))
    if (not all(np.isfinite(v) for v in (high_hz, output_low, output_high, start_s, window_s))
            or high_hz <= low_hz or output_low <= 0 or output_high <= output_low):
        raise ValueError("STFT 频率或时间范围无效")
    if notch_hz is not None and notch_hz not in (50.0, 60.0):
        raise ValueError("陷波仅支持关闭、50Hz 或 60Hz")
    norm_bad = bad_channel_spec.normalized() if bad_channel_spec is not None else BadChannelSpec()
    norm_art = artifact_rejection_spec.normalized() if artifact_rejection_spec is not None else ArtifactRejectionSpec()
    norm_rem = artifact_removal_spec.normalized() if artifact_removal_spec is not None else ArtifactRemovalSpec()
    if execution_context is not None:
        execution_context.check_cancelled()
    if offline_preprocessing is None:
        from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
        offline_preprocessing = OfflineScientificPreprocessingService.for_recordings(recordings)
    if norm_rem.is_active:
        prepared_data, sfreq, names, start_index, stop_index, prepared_evidence = _prepare_continuous_spectrogram_window(
            offline_preprocessing, recording,
            start_s=start_s, window_s=window_s, channels=channels,
            low_hz=low_hz, high_hz=high_hz, output_high=output_high,
            notch_hz=notch_hz, execution_context=execution_context,
            norm_bad=norm_bad, norm_art=norm_art, norm_rem=norm_rem,
        )
    else:
        open_kwargs: dict[str, Any] = {"verify_content_hash": False}
        if norm_bad.is_active:
            open_kwargs["bad_channel_spec"] = norm_bad
        with recordings.open_access_session(recording, **open_kwargs) as session:
            sfreq = float(session.sampling_rate_hz)
            selected = list(session.channel_names) if channels is None else channels
            validate_recording_analysis_input(
                session.sample_count / sfreq, sfreq, session.channel_names,
                float(start_s), float(start_s + window_s), selected,
                frequency_range=(float(low_hz), max(float(high_hz), output_high)),
            )
            if notch_hz is not None and notch_hz >= sfreq / 2:
                raise ValueError("陷波频率必须低于奈奎斯特频率")
            sample_range = SampleRange.from_seconds(float(start_s), float(start_s + window_s), sfreq)
            start_index = sample_range.start_sample
            stop_index = min(session.sample_count, sample_range.end_sample)
            if stop_index - start_index < int(round(4.0 * sfreq)):
                raise ValueError("频谱分析窗口至少需要 4 秒")
            full_spec = OfflinePreprocessingSpec(
                filter_spec=ScientificFilterSpec(
                    low_hz=float(low_hz), high_hz=float(high_hz),
                    notch_hz=None if notch_hz is None else float(notch_hz),
                    filter_phase="zero_phase", scope="bounded_window_with_finite_context",
                ),
                    bad_channels=norm_bad,
                    artifact_rejection=norm_art,
                    artifact_removal=norm_rem,
            )
            prepared = offline_preprocessing.prepare_bounded_window(
                session, start_sample=start_index, end_sample=stop_index,
                channels=channels, low_hz=low_hz, high_hz=high_hz, notch_hz=notch_hz,
                context_s=context_s, algorithm_version=STFT_PREPROCESSING_VERSION,
                execution_context=execution_context,
                preprocessing_spec=full_spec,
                recording=recording,
            )
        prepared_data = prepared.data
        names = list(prepared.channel_names)
        prepared_evidence = prepared.evidence
    actual_start = start_index / sfreq
    # Preserve the existing aggregate Welch gate before per-row STFT quality.
    spectrum = gateway.welch(prepared_data, sfreq, low_hz=low_hz,
                             high_hz=min(max(high_hz, output_high, 30.0),
                                         np.nextafter(sfreq / 2.0, 0.0)))
    if spectrum.gate_failed:
        raise SpectralQualityGateError({
            "clean_segments": spectrum.clean_epochs, "total_segments": spectrum.total_epochs,
            "clean_ratio": spectrum.signal_quality, "gate_failed": spectrum.gate_failed,
            "rejected_reasons": list(spectrum.rejected_reasons),
            "evidence": {**spectrum.evidence, "preprocessing": prepared_evidence},
        })
    # Integrate standard bands before cropping the returned frequency axis.
    times, freqs, values, quality = gateway.spectrogram(
        prepared_data, sfreq,
        low_hz=min(output_low, min(edges[0] for edges in FREQUENCY_BANDS.values())),
        high_hz=min(max(output_high, max(edges[1] for edges in FREQUENCY_BANDS.values())),
                    np.nextafter(sfreq / 2.0, 0.0)),
    )
    frequency_mask = (freqs >= output_low) & (freqs <= output_high)
    if not np.any(frequency_mask):
        raise ValueError("请求的 STFT 频率范围没有可用频率点")
    power_uv = values[:, :, frequency_mask] * 1e12
    power_db = density_uv_to_db(power_uv)
    linear_values = {name: power_uv[:, index, :].tolist() for index, name in enumerate(names)}
    db_values = {name: power_db[:, index, :].tolist() for index, name in enumerate(names)}
    band_series: dict[str, dict[str, list[float] | None]] = {}
    for index, name in enumerate(names):
        ch_values = values[:, index, :]
        finite_rows = np.isfinite(ch_values).all(axis=1)
        ch_bands: dict[str, list[float] | None] = {}
        for band, (low, high) in FREQUENCY_BANDS.items():
            if not (low >= freqs[0] and high <= freqs[-1]):
                ch_bands[band] = [None] * ch_values.shape[0]
                continue
            out_vec = np.full(ch_values.shape[0], float("nan"), dtype=np.float64)
            if np.any(finite_rows):
                out_vec[finite_rows] = np.asarray(gateway.integrate_band(freqs, ch_values[finite_rows], low, high), dtype=np.float64) * 1e12
            ch_bands[band] = out_vec.tolist()
        band_series[name] = ch_bands
    for item in quality:
        item["center_s"] = float(item["center_s"]) + actual_start
        item["start_s"] = float(item["start_s"]) + actual_start
        item["end_s"] = float(item["end_s"]) + actual_start
    if execution_context is not None:
        execution_context.check_cancelled()
    source = recordings.analysis_signal_provenance(recording)
    return {
        "recording_id": recording.id,
        "window_start_s": actual_start,
        "window_duration_s": (stop_index - start_index) / sfreq,
        "sfreq_hz": float(sfreq),
        "channels": names,
        "analysis_reference": source["analysis_reference"],
        "signal_source": source,
        "times_s": (times + actual_start).tolist(),
        "frequencies_hz": freqs[frequency_mask].tolist(),
        "power": linear_values,
        "power_linear": linear_values,
        "power_db": db_values,
        "band_power_timeseries": band_series,
        "units": "uV^2/Hz",
        "power_linear_units": "uV^2/Hz",
        "power_db_units": STFT_DB_UNIT,
        "band_power_timeseries_units": "uV^2",
        "analysis_algorithm_version": STFT_PREPROCESSING_VERSION,
        "spectrogram_contract_version": SPECTROGRAM_VERSION,
        "algorithm_version": SPECTROGRAM_VERSION,
        "frequency_range_hz": {"low_hz": output_low, "high_hz": output_high},
        "filter_frequency_range_hz": {"low_hz": float(low_hz), "high_hz": float(high_hz)},
        "notch_hz": notch_hz,
        "preprocessing": prepared_evidence,
        "segment_s": 4.0,
        "step_s": 1.0,
        "quality": {
            "windows": quality,
            "clean_windows": sum(item["status"] == "clean" for item in quality),
            "total_windows": len(quality),
            "bad_windows": sum(item["status"] == "bad" for item in quality),
            "evidence": {
                "schema_version": "spectrogram-window-evidence-v1",
                "transform_padding": {"used": False, "kind": "none", "samples": 0},
                "gap_detected_windows": sum(bool(item["gap"]["detected"]) for item in quality),
            },
        },
    }
