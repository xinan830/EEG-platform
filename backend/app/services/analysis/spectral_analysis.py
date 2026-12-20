"""Offline spectral use cases built on a recording data loader.

The service composes shared continuous preprocessing and spectral response envelopes.
File catalog and waveform responsibilities stay separate.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

import numpy as np

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.contracts.types import SampleRange
from app.scientific.contracts.spectrogram import STFT_PREPROCESSING_VERSION
from app.scientific.primitives import DEFAULT_SPECTRAL_GATEWAY, ScientificSpectralGateway, merge_bad_intervals
from .shared_spectrum import shared_spectrum as call_spectrum_estimator
from app.models.analysis_config import AnalysisConfigRequest
from app.models.recording import RecordingSummary
from app.services.preprocessing.analysis_preprocess_cache import PreprocessedRecording
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.analysis.analysis_input_validation import validate_recording_analysis_input


from app.services.analysis.spectrum_contract import (
    FREQUENCY_BANDS, POWERLINE_NOTCH_HZ, POWERLINE_NOTCH_Q,
    build_spectrum_response, configured_provenance, validate_spectrum_request,
)


class SpectralAnalysisService:
    """Compute frozen PSD and spectrogram contracts from one recording loader."""

    def __init__(self, recordings: Any, offline_preprocessing: OfflineScientificPreprocessingService, spectral_gateway: ScientificSpectralGateway | None = None):
        self.recordings = recordings
        self.offline_preprocessing = offline_preprocessing
        self.spectral_gateway = spectral_gateway or DEFAULT_SPECTRAL_GATEWAY

    def _prepare_spectrum_source(
        self,
        recording: RecordingSummary,
        *,
        requested_start: float,
        window_s: float,
        channels: list[str] | None,
        filter_low_hz: float,
        filter_high_hz: float,
        notch_hz: float | None,
        execution_context: Any,
        preprocessing_scope: str,
        bad_channel_spec: Any,
        artifact_rejection_spec: Any,
        artifact_removal_spec: Any,
        _preprocessed: PreprocessedRecording | None,
    ) -> tuple[np.ndarray, float, list[str], dict[str, object] | None, int | None]:
        has_offline_specs = any(
            spec is not None and spec.normalized().is_active
            for spec in (bad_channel_spec, artifact_rejection_spec, artifact_removal_spec)
        )
        cached = (
            _preprocessed
            if _preprocessed is not None
            else self.offline_preprocessing.prepare_continuous(
                recording, low_hz=filter_low_hz, high_hz=filter_high_hz, notch_hz=notch_hz,
                execution_context=execution_context, channels=channels,
                bad_channel_spec=bad_channel_spec,
                artifact_rejection_spec=artifact_rejection_spec,
                artifact_removal_spec=artifact_removal_spec,
            )
        )
        filtered_all, sfreq, names = cached.data, cached.sfreq, list(cached.channel_names)
        bounded_evidence: dict[str, object] | None = None
        if has_offline_specs or cached.artifact_intervals or cached.artifact_removal_evidence is not None:
            total_samples = int(len(filtered_all))
            intervals = merge_bad_intervals(
                [(seg.start_sample, seg.end_sample) for seg in cached.artifact_intervals], total_samples,
            )
            rejected_samples = sum(end - start for start, end in intervals)
            clean_ratio = 1.0 if total_samples == 0 else round(float(1.0 - rejected_samples / total_samples), 6)
            bounded_evidence = {
                "scope": "whole_recording_before_window_slice",
                "bad_channels": bad_channel_spec.normalized().to_evidence() if bad_channel_spec is not None else None,
                "artifact_rejection": (
                    {
                        **artifact_rejection_spec.normalized().to_evidence(),
                        "detected_interval_count": len(cached.artifact_intervals),
                        "rejected_sample_count": rejected_samples,
                        "clean_ratio": clean_ratio,
                        "segments": [seg.to_dict(sfreq) for seg in cached.artifact_intervals],
                    }
                    if artifact_rejection_spec is not None
                    else None
                ),
                "artifact_removal": cached.artifact_removal_evidence,
            }
        return filtered_all, sfreq, names, bounded_evidence, None

    def _slice_and_validate_spectrum_window(
        self,
        recording: RecordingSummary,
        *,
        filtered_all: np.ndarray,
        sfreq: float,
        names: list[str],
        channels: list[str] | None,
        filter_high_hz: float,
        output_high_hz: float,
        notch_hz: float | None,
        requested_start: float,
        requested_end: float,
        window_s: float,
        bounded: bool,
        bounded_start_sample: int | None,
        bounded_evidence: dict[str, object] | None,
    ) -> tuple[np.ndarray, float, list[str], dict[str, object] | None]:
        available = {name.casefold(): name for name in names}
        requested = names if channels is None else [available.get(item.casefold()) for item in channels]
        if any(item is None for item in requested):
            raise ValueError("频谱分析请求包含不存在的通道")
        requested_names = [item for item in requested if item is not None]
        if not requested_names:
            raise ValueError("频谱分析至少需要一个通道")
        indexes = [names.index(item) for item in requested_names]
        if filter_high_hz >= sfreq / 2.0 or output_high_hz >= sfreq / 2.0:
            raise ValueError(f"PSD 最高频率必须低于奈奎斯特频率（{sfreq / 2:g}Hz）")
        if notch_hz is not None and float(notch_hz) >= sfreq / 2.0:
            raise ValueError(f"陷波频率必须低于奈奎斯特频率（{sfreq / 2:g}Hz）")
        duration_s = float(recording.duration_s) if bounded else len(filtered_all) / sfreq
        validate_recording_analysis_input(
            duration_s, sfreq, names, requested_start, requested_end, requested_names,
        )
        range_start = bounded_start_sample / sfreq if bounded_start_sample is not None else requested_start
        sample_range = SampleRange.from_seconds(range_start, requested_end, sfreq)
        start_index = 0 if bounded else sample_range.start_sample
        stop_index = len(filtered_all) if bounded else min(len(filtered_all), sample_range.end_sample)
        actual_start = range_start if bounded else start_index / sfreq
        window = filtered_all[start_index:stop_index, :] if indexes == list(range(len(names))) else filtered_all[start_index:stop_index, :][:, indexes]
        if bounded_evidence and bounded_evidence.get("artifact_removal"):
            from app.scientific.artifact_removal_validity import project_application_validity

            removal = bounded_evidence["artifact_removal"]
            bounded_evidence = {**bounded_evidence, "artifact_removal": {**removal,
                "application_validity": project_application_validity(
                    removal.get("application_validity"), start_index, stop_index, requested_names),
            }}
        if len(window) < int(round(float(ANALYSIS_CONTRACT["welch_segment_s"]) * sfreq)):
            raise ValueError("频谱分析窗口至少需要 4 秒")
        return window, actual_start, requested_names, bounded_evidence

    def load_spectrum(
        self,
        recording: RecordingSummary,
        start_s: float = 0.0,
        window_s: float = 30.0,
        channels: list[str] | None = None,
        *,
        low_hz: float = 1.0,
        high_hz: float = 50.0,
        notch_hz: float | None = POWERLINE_NOTCH_HZ,
        filter_low_hz: float | None = None,
        filter_high_hz: float | None = None,
        output_low_hz: float | None = None,
        output_high_hz: float | None = None,
        execution_context: Any = None,
        preprocessing_scope: str = "configured_continuous_before_slice",
        quality_policy: str = "strict",
        include_welch_segments: bool = False,
        bad_channel_spec: Any = None,
        artifact_rejection_spec: Any = None,
        artifact_removal_spec: Any = None,
        _preprocessed: PreprocessedRecording | None = None,
    ) -> dict[str, object]:
        """Return the current PSD, absolute band power, and relative power contract."""
        filter_low, filter_high, out_low, out_high, requested_start, requested_end = validate_spectrum_request(
            recording, start_s=start_s, window_s=window_s, low_hz=low_hz, high_hz=high_hz,
            notch_hz=notch_hz, filter_low_hz=filter_low_hz, filter_high_hz=filter_high_hz,
            output_low_hz=output_low_hz, output_high_hz=output_high_hz, quality_policy=quality_policy,
        )
        bounded = False
        filtered_all, sfreq, names, bounded_evidence, bounded_start = self._prepare_spectrum_source(
            recording, requested_start=requested_start, window_s=window_s, channels=channels,
            filter_low_hz=filter_low, filter_high_hz=filter_high, notch_hz=notch_hz,
            execution_context=execution_context, preprocessing_scope=preprocessing_scope,
            bad_channel_spec=bad_channel_spec, artifact_rejection_spec=artifact_rejection_spec,
            artifact_removal_spec=artifact_removal_spec, _preprocessed=_preprocessed,
        )
        window, actual_start, requested_names, bounded_evidence = self._slice_and_validate_spectrum_window(
            recording, filtered_all=filtered_all, sfreq=sfreq, names=names, channels=channels,
            filter_high_hz=filter_high, output_high_hz=out_high, notch_hz=notch_hz,
            requested_start=requested_start, requested_end=requested_end, window_s=window_s,
            bounded=bounded, bounded_start_sample=bounded_start, bounded_evidence=bounded_evidence,
        )
        # Keep the standard 1-30 Hz bands available as evidence even when the
        # requested PSD display range is narrower. The final returned axis is
        # still clipped to exactly [low_hz, high_hz].
        band_floor = min(edge[0] for edge in FREQUENCY_BANDS.values())
        band_ceiling = max(edge[1] for edge in FREQUENCY_BANDS.values())
        estimator_args = {"low_hz": min(filter_low, out_low, band_floor), "high_hz": max(filter_high, out_high, band_ceiling)}
        seg_cache = None if bounded else getattr(execution_context, "welch_segment_cache", None)
        spectrum = call_spectrum_estimator(
            self.spectral_gateway, window, sfreq, quality_policy=quality_policy,
            preprocessing=self.offline_preprocessing, check=getattr(execution_context, "check_cancelled", None),
            include_welch_segments=include_welch_segments, segment_cache=seg_cache,
            source_array=filtered_all, channel_names=requested_names,
            window_start_sample=int(round(actual_start * sfreq)), **estimator_args,
        )
        return build_spectrum_response(
            self.spectral_gateway, self.recordings,
            recording, window=window, sfreq=sfreq, actual_start=actual_start,
            requested_names=requested_names, spectrum=spectrum,
            filter_low_hz=filter_low, filter_high_hz=filter_high,
            output_low_hz=out_low, output_high_hz=out_high, notch_hz=notch_hz,
            preprocessing_scope=preprocessing_scope, quality_policy=quality_policy,
            include_welch_segments=include_welch_segments, bounded_evidence=bounded_evidence,
        )

    def load_spectrogram(
        self, recording: RecordingSummary, start_s: float = 0.0,
        window_s: float = 30.0, channels: list[str] | None = None, *,
        low_hz: float = 1.0, high_hz: float = 50.0,
        notch_hz: float | None = POWERLINE_NOTCH_HZ, output_low_hz: float | None = None,
        output_high_hz: float | None = None, execution_context: Any = None,
        bad_channel_spec: Any = None, artifact_rejection_spec: Any = None,
        artifact_removal_spec: Any = None,
    ) -> dict[str, object]:
        """Execute current STFT without entering whole-record preprocessing."""
        from app.services.analysis.spectrogram_source import load_spectrogram

        return load_spectrogram(
            self.recordings, self.spectral_gateway, recording, start_s, window_s, channels,
            low_hz=low_hz, high_hz=high_hz, notch_hz=notch_hz,
            output_low_hz=output_low_hz, output_high_hz=output_high_hz,
            execution_context=execution_context,
            bad_channel_spec=bad_channel_spec,
            artifact_rejection_spec=artifact_rejection_spec,
            artifact_removal_spec=artifact_removal_spec,
            offline_preprocessing=self.offline_preprocessing,
        )

    def load_configured_spectrum(
        self,
        recording: RecordingSummary,
        config: AnalysisConfigRequest,
        spectrum_loader: Callable[..., dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """Apply timing metadata around frozen PSD math without changing it."""
        requested = config.model_dump(mode="json")
        requested_duration = config.time.end_s - config.time.start_s
        loader = spectrum_loader or self.load_spectrum
        if config.preprocessing is not None:
            bad_spec, art_spec, rem_spec = config.preprocessing.to_specs()
            payload = loader(
                recording, config.time.start_s, requested_duration, config.channels,
                bad_channel_spec=bad_spec, artifact_rejection_spec=art_spec, artifact_removal_spec=rem_spec,
            )
        else:
            payload = loader(recording, config.time.start_s, requested_duration, config.channels)
        actual_start = float(payload["window_start_s"])
        actual_end = actual_start + float(payload["window_duration_s"])
        sample_tolerance = 1.5 / float(payload["sfreq_hz"])
        if config.mode == "static" and config.time.end_s > actual_end + sample_tolerance:
            raise ValueError(f"静态频谱分析区间超出文件范围，文件实际结束时间为 {actual_end:.3f} s")
        execution = {
            "mode": config.mode,
            "channels": payload["channels"],
            "requested_time": requested["time"],
            "actual_time": {"start_s": actual_start, "end_s": actual_end, "duration_s": actual_end - actual_start},
            "dynamic_window_s": config.dynamic_window_s,
            "refresh_step_s": config.refresh_step_s,
            "preprocessing": payload["filter_contract"],
            "welch": payload["welch_contract"],
        }
        canonical = json.dumps(execution, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        config_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12].upper()
        payload.update({
            "algorithm_version": "offline-spectral-v4-configurable",
            "baseline_algorithm_version": ANALYSIS_CONTRACT["algorithm_version"],
            "requested_config": requested,
            "execution_config": execution,
            "requested_start_s": config.time.start_s,
            "requested_end_s": config.time.end_s,
            "requested_window_s": requested_duration,
            "actual_start_s": actual_start,
            "actual_end_s": actual_end,
            "actual_duration_s": actual_end - actual_start,
            "analysis_config_hash": config_hash,
            "warmup": config.mode == "dynamic" and payload["window_duration_s"] < config.dynamic_window_s,
        })
        payload["analysis_provenance"] = configured_provenance(payload, mode=config.mode, requested_time=requested["time"], actual_start=actual_start, actual_end=actual_end, config_hash=config_hash, quality=dict(payload["quality"]))
        return payload

    def load_configured_spectrogram(
        self,
        recording: RecordingSummary,
        config: AnalysisConfigRequest,
        spectrogram_loader: Callable[..., dict[str, object]] | None = None,
    ) -> dict[str, object]:
        """Add the current bounded spectrogram traceability envelope."""
        if config.mode != "spectrogram":
            raise ValueError("时频图配置的 mode 必须为 spectrogram")
        requested = config.model_dump(mode="json")
        requested_duration = config.time.end_s - config.time.start_s
        loader = spectrogram_loader or self.load_spectrogram
        if config.preprocessing is not None:
            bad_spec, art_spec, rem_spec = config.preprocessing.to_specs()
            payload = loader(
                recording, config.time.start_s, requested_duration, config.channels,
                bad_channel_spec=bad_spec, artifact_rejection_spec=art_spec, artifact_removal_spec=rem_spec,
            )
        else:
            payload = loader(recording, config.time.start_s, requested_duration, config.channels)
        actual_start = float(payload["window_start_s"])
        actual_end = actual_start + float(payload["window_duration_s"])
        sample_tolerance = 1.5 / float(payload.get("sfreq_hz", 1.0))
        if config.time.end_s > actual_end + sample_tolerance:
            raise ValueError(f"时频图分析区间超出文件范围，文件实际结束时间为 {actual_end:.3f} s")
        custom_range = config.custom_frequency_range
        if custom_range is not None:
            freqs = np.asarray(payload["frequencies_hz"], dtype=float)
            source = payload.get("power_linear", payload["power"])
            custom_series: dict[str, list[float]] = {}
            for name in payload["channels"]:
                rows = np.asarray(source[name], dtype=float)
                custom_series[name] = [
                    float(self.spectral_gateway.integrate_band(freqs, row, custom_range.low_hz, custom_range.high_hz))
                    if np.isfinite(row).all() else float("nan")
                    for row in rows
                ]
            payload["custom_band_power_timeseries"] = custom_series
            payload["custom_band"] = {
                "low_hz": custom_range.low_hz,
                "high_hz": custom_range.high_hz,
                "unit": "uV^2",
                "integration": "trapezoid_with_interpolated_boundaries",
                "frequency_resolution_hz": float(freqs[1] - freqs[0]) if len(freqs) > 1 else None,
                "frequency_points_hz": freqs[(freqs >= custom_range.low_hz) & (freqs <= custom_range.high_hz)].tolist(),
                "algorithm_version": "spectrogram-custom-band-v1",
            }
        execution = {
            "mode": "spectrogram",
            "channels": payload["channels"],
            "requested_time": requested["time"],
            "actual_time": {"start_s": actual_start, "end_s": actual_end, "duration_s": actual_end - actual_start},
            "segment_s": payload["segment_s"],
            "step_s": payload["step_s"],
            "frequency_range_hz": [payload["frequency_range_hz"]["low_hz"], payload["frequency_range_hz"]["high_hz"]],
            "preprocessing": payload["preprocessing"],
            "custom_frequency_range": requested.get("custom_frequency_range"),
            "time_axis": "window_center",
            "matrix_shape": [len(payload["times_s"]), len(payload["frequencies_hz"])],
            "quality_gate": "shared_peak_threshold_per_window",
        }
        canonical = json.dumps(execution, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        time_bins = len(payload["times_s"])
        frequency_bins = len(payload["frequencies_hz"])
        config_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12].upper()
        payload.update({
            "algorithm_version": "spectrogram-v4-bounded-notch-configurable",
            "analysis_algorithm_version": STFT_PREPROCESSING_VERSION,
            "spectrogram_contract_version": "spectrogram-v4-bounded-notch",
            "baseline_algorithm_version": "spectrogram-v4-bounded-notch",
            "requested_config": requested,
            "execution_config": execution,
            "requested_start_s": config.time.start_s,
            "requested_end_s": config.time.end_s,
            "requested_window_s": requested_duration,
            "actual_start_s": actual_start,
            "actual_end_s": actual_end,
            "actual_duration_s": actual_end - actual_start,
            "analysis_config_hash": config_hash,
            "warmup": False,
            "time_bins": time_bins,
            "frequency_bins": frequency_bins,
            "matrix_shape": [time_bins, frequency_bins],
            "first_center_s": payload["times_s"][0] if time_bins else None,
            "last_center_s": payload["times_s"][-1] if time_bins else None,
        })
        payload["analysis_provenance"] = configured_provenance(payload, mode="spectrogram", requested_time=requested["time"], actual_start=actual_start, actual_end=actual_end, config_hash=config_hash, quality=dict(payload.get("quality", {})))
        return payload
