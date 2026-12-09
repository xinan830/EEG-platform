from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import AlgorithmConfigBase, AlgorithmExecutionSnapshot, AlgorithmInputs, AlgorithmFailure, AlgorithmResult, AlgorithmSeriesResult
from app.algorithm_runtime.parameter_schema import AlgorithmParameter, ParameterOption, ParameterSchema
from app.algorithm_runtime.windows import build_dynamic_analysis_frames, controlled_frames
from app.algorithm_runtime.scalar_window import ScalarDynamicWindowCapability
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.primitives.spectral import default_scientific_workers
from app.scientific.contracts.types import SampleRange
from app.scientific.quality import SpectralQualityGateError
from app.algorithms.spectral_snapshot import spectral_execution_snapshot
from app.algorithms.iapf.official import model_evidence

from .compute import compute_theta_beta
from .config import ThetaBetaConfig
from .manifest import MANIFEST


class ThetaBetaAlgorithm(ScalarDynamicWindowCapability):
    window_preprocessing_scope = "whole_recording_before_window_slice"
    windows_independent = True
    manifest = MANIFEST
    on_demand_default_enabled = True
    config_model = ThetaBetaConfig

    def _execute_frame(self, inputs: AlgorithmInputs, config: ThetaBetaConfig,
                       start_s: float, end_s: float) -> AlgorithmResult:
        iapf_spectrum, iapf_roi_info = self._load_iapf_roi(
            inputs.payload, channel=inputs.channel, start_s=start_s,
            window_s=end_s - start_s, notch_hz=config.notch_hz,
            frequency_mode=config.frequency_mode,
        )
        return compute_theta_beta(
            self._load(inputs.payload, channel=inputs.channel, start_s=start_s,
                       window_s=end_s - start_s, notch_hz=config.notch_hz),
            channel=inputs.channel,
            requested_range={"start_s": start_s, "end_s": end_s},
            actual_range={"start_s": start_s, "end_s": end_s},
            frequency_mode=config.frequency_mode,
            iapf_spectrum=iapf_spectrum, iapf_roi_info=iapf_roi_info,
        )

    def parameter_schema(self) -> ParameterSchema:
        return ParameterSchema(parameters=[
            AlgorithmParameter(key="channel", label_zh="分析通道", value_type="string", description_zh="从原始记录通道中选择一个通道。"),
            AlgorithmParameter(key="mode", label_zh="分析模式", value_type="enum", options=[ParameterOption(value="static", label_zh="静态"), ParameterOption(value="dynamic", label_zh="动态")]),
            AlgorithmParameter(key="frequency_mode", label_zh="频段模式", value_type="enum", default="standard", options=[ParameterOption(value="standard", label_zh="标准频段"), ParameterOption(value="individualized", label_zh="IAF 相对频段")]),
            AlgorithmParameter(key="start_s", label_zh="分析开始", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="end_s", label_zh="分析结束", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="window_s", label_zh="动态分析窗口", value_type="number", unit="s", minimum=4, step=1, required=False),
            AlgorithmParameter(key="step_s", label_zh="刷新步长", value_type="number", unit="s", minimum=0.1, maximum=10, step=0.1, required=False),
        ])

    def requested_channels(self, config: AlgorithmConfigBase) -> list[str]:
        return [config.channel]

    def execution_snapshot(self, config: AlgorithmConfigBase) -> AlgorithmExecutionSnapshot:
        snapshot = spectral_execution_snapshot(config)
        if isinstance(config, ThetaBetaConfig) and config.frequency_mode == "individualized":
            snapshot.quality_rules["iapf_model"] = model_evidence()
        return snapshot

    def resolve_inputs(self, recording: Any, config: ThetaBetaConfig) -> AlgorithmInputs:
        labels = list(getattr(recording, "channel_names", getattr(recording, "channels", [])))
        selected = next((label for label in labels if str(label).casefold() == config.channel.casefold()), None)
        if selected is None:
            raise ValueError(f"未知原始通道: {config.channel}")
        return AlgorithmInputs(
            recording_id=str(getattr(recording, "id", getattr(recording, "recording_id", "unknown"))),
            channel=str(selected),
            sfreq_hz=float(getattr(recording, "sfreq_hz", 1.0)),
            duration_s=float(getattr(recording, "duration_s", config.end_s)),
            payload=recording,
        )

    @staticmethod
    def _load(recording: Any, *, channel: str, start_s: float, window_s: float, notch_hz: float | None) -> Any:
        loader: Callable[..., Any] = getattr(recording, "load_spectrum")
        return loader(start_s=start_s, window_s=window_s, channels=[channel], notch_hz=notch_hz)

    @staticmethod
    def _load_iapf_roi(recording: Any, *, channel: str, start_s: float, window_s: float,
                       notch_hz: float | None, frequency_mode: str) -> tuple[Any, dict[str, Any] | None]:
        if frequency_mode != "individualized" or not hasattr(recording, "load_posterior_roi_spectrum"):
            return None, None
        spectrum, plan = recording.load_posterior_roi_spectrum(
            start_s=start_s, window_s=window_s, preferred_channel=channel, notch_hz=notch_hz,
        )
        return spectrum, plan.to_evidence()

    def execute_static(self, inputs: AlgorithmInputs, config: ThetaBetaConfig) -> AlgorithmResult:
        duration = config.end_s - config.start_s
        iapf_spectrum, iapf_roi_info = self._load_iapf_roi(
            inputs.payload, channel=inputs.channel, start_s=config.start_s,
            window_s=duration, notch_hz=config.notch_hz, frequency_mode=config.frequency_mode,
        )
        return compute_theta_beta(
            self._load(inputs.payload, channel=inputs.channel, start_s=config.start_s, window_s=duration, notch_hz=config.notch_hz),
            channel=inputs.channel,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": config.start_s, "end_s": config.end_s},
            frequency_mode=config.frequency_mode,
            iapf_spectrum=iapf_spectrum, iapf_roi_info=iapf_roi_info,
        )

    def execute_dynamic(self, inputs: AlgorithmInputs, config: ThetaBetaConfig) -> AlgorithmSeriesResult:
        policy = self.manifest.dynamic_policy
        window_s = config.window_s or policy.default_window_s
        step_s = config.step_s or policy.refresh_step_s
        frames = build_dynamic_analysis_frames(config.start_s, config.end_s, duration_s=inputs.duration_s,
            window_s=window_s, step_s=step_s, minimum_window_s=policy.minimum_window_s,
            allow_warmup=policy.allow_warmup)
        results: list[AlgorithmResult] = []
        if (
            callable(getattr(inputs.payload, "iter_batch_strict_spectra", None))
            and type(self)._load is ThetaBetaAlgorithm._load
            and type(self)._load_iapf_roi is ThetaBetaAlgorithm._load_iapf_roi
            and "load_spectrum" not in getattr(getattr(inputs.payload, "_spectral_analysis", None), "__dict__", {})
        ):
            sfreq = float(inputs.sfreq_hz)
            total_samples = int(round(inputs.duration_s * sfreq))
            frame_bounds = [
                (sample_range.start_sample, min(total_samples, sample_range.end_sample))
                for f in frames
                for sample_range in (SampleRange.from_seconds(f.window_start_s, f.window_end_s, sfreq),)
            ]
            low_hz, high_hz = (float(v) for v in ANALYSIS_CONTRACT["bandpass_hz"])
            ch_iter = inputs.payload.iter_batch_strict_spectra(
                frame_bounds, channels=[inputs.channel],
                filter_low_hz=low_hz, filter_high_hz=high_hz,
                output_low_hz=low_hz, output_high_hz=high_hz, notch_hz=config.notch_hz,
            )
            use_roi = config.frequency_mode == "individualized" and hasattr(inputs.payload, "load_posterior_roi_spectrum")
            if use_roi:
                from app.services.analysis.batch_strict_spectral_source import resolve_batch_posterior_roi

                roi_plan = resolve_batch_posterior_roi(inputs.payload, inputs.channel)
                roi_info = roi_plan.to_evidence()
                roi_iter = inputs.payload.iter_batch_strict_spectra(
                    frame_bounds, channels=list(roi_plan.source_channels),
                    filter_low_hz=low_hz, filter_high_hz=high_hz,
                    output_low_hz=1.0, output_high_hz=30.0, notch_hz=config.notch_hz,
                    posterior_roi_plan=roi_plan,
                )
            else:
                roi_info = None
                roi_iter = None

            def _eval_one(item: tuple[int, Any, Any]) -> AlgorithmResult:
                global_w, spec_or_exc, roi_or_exc = item
                frame = frames[global_w]
                requested_range = {"start_s": frame.window_start_s, "end_s": frame.window_end_s}
                for exc in (spec_or_exc, roi_or_exc):
                    if isinstance(exc, SpectralQualityGateError):
                        quality = dict(exc.quality)
                        return AlgorithmResult(
                            value=None, unit="dimensionless", channel=inputs.channel,
                            requested_range=requested_range, actual_range=requested_range,
                            quality="gate_failed",
                            failure=AlgorithmFailure(code="PSD_QUALITY_GATE_FAILED", message="当前动态窗口未通过 PSD 质量门", detail=quality),
                            evidence={
                                "source_quality": {key: quality[key] for key in (
                                    "clean_segments", "total_segments", "clean_ratio", "gate_failed", "rejected_reasons",
                                ) if key in quality},
                                "spectral_evidence": dict(quality.get("evidence", {})),
                            },
                        )
                return compute_theta_beta(
                    spec_or_exc, channel=inputs.channel,
                    requested_range=requested_range, actual_range=requested_range,
                    frequency_mode=config.frequency_mode,
                    iapf_spectrum=roi_or_exc, iapf_roi_info=roi_info if roi_or_exc is not None else None,
                )

            for ch_chunk in ch_iter:
                roi_chunk = next(roi_iter) if roi_iter is not None else None
                chunk_items = []
                for local_w in range(ch_chunk.stop_index - ch_chunk.start_index):
                    global_w = ch_chunk.start_index + local_w
                    s_sample, e_sample = frame_bounds[global_w]
                    try:
                        spec_obj: Any = ch_chunk.build_window_estimate(local_w, s_sample, e_sample)
                    except SpectralQualityGateError as exc:
                        spec_obj = exc
                    roi_obj: Any = None
                    if roi_chunk is not None and not isinstance(spec_obj, SpectralQualityGateError):
                        try:
                            roi_obj = roi_chunk.build_window_estimate(local_w, s_sample, e_sample)
                        except SpectralQualityGateError as exc:
                            roi_obj = exc
                    chunk_items.append((global_w, spec_obj, roi_obj))
                if use_roi and len(chunk_items) >= 8:
                    with ThreadPoolExecutor(max_workers=default_scientific_workers(), thread_name_prefix="theta-beta") as pool:
                        results.extend(pool.map(_eval_one, chunk_items))
                else:
                    results.extend(_eval_one(item) for item in chunk_items)
                if inputs.execution_context is not None and hasattr(inputs.execution_context, "advance_completed"):
                    inputs.execution_context.advance_completed(ch_chunk.stop_index - ch_chunk.start_index)
        else:
            for frame in controlled_frames(frames, inputs.execution_context):
                requested_range = {"start_s": frame.window_start_s, "end_s": frame.window_end_s}
                try:
                    spectrum = self._load(
                        inputs.payload, channel=inputs.channel,
                        start_s=frame.window_start_s, window_s=frame.actual_window_s, notch_hz=config.notch_hz,
                    )
                    iapf_spectrum, iapf_roi_info = self._load_iapf_roi(
                        inputs.payload, channel=inputs.channel,
                        start_s=frame.window_start_s, window_s=frame.actual_window_s,
                        notch_hz=config.notch_hz, frequency_mode=config.frequency_mode,
                    )
                    results.append(compute_theta_beta(
                        spectrum, channel=inputs.channel,
                        requested_range=requested_range, actual_range=requested_range,
                        frequency_mode=config.frequency_mode,
                        iapf_spectrum=iapf_spectrum, iapf_roi_info=iapf_roi_info,
                    ))
                except SpectralQualityGateError as exc:
                    # Preserve the rejected point and continue with later windows.
                    quality = dict(exc.quality)
                    results.append(AlgorithmResult(
                        value=None, unit="dimensionless", channel=inputs.channel,
                        requested_range=requested_range, actual_range=requested_range,
                        quality="gate_failed",
                        failure=AlgorithmFailure(
                            code="PSD_QUALITY_GATE_FAILED",
                            message="当前动态窗口未通过 PSD 质量门",
                            detail=quality,
                        ),
                        evidence={
                            "source_quality": {key: quality[key] for key in (
                                "clean_segments", "total_segments", "clean_ratio",
                                "gate_failed", "rejected_reasons",
                            ) if key in quality},
                            "spectral_evidence": dict(quality.get("evidence", {})),
                        },
                    ))
        return AlgorithmSeriesResult(
            values=[result.value for result in results],
            time_s=[frame.time_s for frame in frames],
            unit="dimensionless",
            channel=inputs.channel,
            windows=[{"start_s": frame.window_start_s, "end_s": frame.window_end_s} for frame in frames],
            quality=[result.quality for result in results],
            failures=[result.failure for result in results],
            states=["Rejected" if result.failure and result.quality == "gate_failed" else "Unavailable" if result.failure else frame.state for frame, result in zip(frames, results, strict=True)],
            point_evidence=[result.evidence for result in results],
            evidence={"points": len(results)},
        )
