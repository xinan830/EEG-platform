from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import AlgorithmConfigBase, AlgorithmExecutionSnapshot, AlgorithmInputs, AlgorithmFailure, AlgorithmResult
from app.algorithms.iapf.diagnostics import IapfAlgorithmSeriesResult
from app.algorithm_runtime.parameter_schema import AlgorithmParameter, ParameterOption, ParameterSchema
from app.algorithm_runtime.windows import build_dynamic_analysis_frames, execute_ordered_frames
from app.algorithm_runtime.scalar_window import ScalarDynamicWindowCapability
from app.scientific.primitives.spectral import default_scientific_workers
from app.scientific.contracts.types import SampleRange
from app.scientific.quality import SpectralQualityGateError
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.algorithms.spectral_snapshot import spectral_execution_snapshot

from .compute import compute_iapf
from .config import IapfConfig
from .manifest import MANIFEST
from .official import model_evidence


class IapfAlgorithm(ScalarDynamicWindowCapability):
    window_preprocessing_scope = "whole_recording_before_window_slice"
    manifest = MANIFEST
    windows_independent = True
    on_demand_default_enabled = True
    config_model = IapfConfig

    def _execute_frame(self, inputs: AlgorithmInputs, config: IapfConfig,
                       start_s: float, end_s: float) -> AlgorithmResult:
        spectrum, roi_info = self._load(
            inputs.payload, channel=inputs.channel, start_s=start_s,
            window_s=end_s - start_s, notch_hz=config.notch_hz,
        )
        result = compute_iapf(
            spectrum,
            channel=inputs.channel,
            requested_range={"start_s": start_s, "end_s": end_s},
            actual_range={"start_s": start_s, "end_s": end_s},
            include_diagnostics=True,
            roi_info=roi_info,
        )
        if result.fit_diagnostics is not None:
            result.evidence["extensions"]["iapf_fit"] = result.fit_diagnostics.window_payload()
        return result

    def parameter_schema(self) -> ParameterSchema:
        return ParameterSchema(parameters=[
            AlgorithmParameter(key="channel", label_zh="分析通道", value_type="string", description_zh="从原始记录通道中选择一个通道。"),
            AlgorithmParameter(key="mode", label_zh="分析模式", value_type="enum", options=[ParameterOption(value="static", label_zh="静态"), ParameterOption(value="dynamic", label_zh="动态")]),
            AlgorithmParameter(key="start_s", label_zh="分析开始", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="end_s", label_zh="分析结束", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="window_s", label_zh="动态分析窗口", value_type="number", unit="s", minimum=4, step=1, required=False),
            AlgorithmParameter(key="step_s", label_zh="刷新步长", value_type="number", unit="s", minimum=0.1, maximum=10, step=0.1, required=False),
        ])

    def requested_channels(self, config: AlgorithmConfigBase) -> list[str]:
        return [config.channel]

    def execution_snapshot(self, config: AlgorithmConfigBase) -> AlgorithmExecutionSnapshot:
        low_hz, high_hz = ANALYSIS_CONTRACT["bandpass_hz"]
        snapshot = spectral_execution_snapshot(config, low_hz=low_hz, high_hz=high_hz, notch_hz=config.notch_hz)
        snapshot.quality_rules["iapf_model"] = model_evidence()
        return snapshot

    def resolve_inputs(self, recording: Any, config: IapfConfig) -> AlgorithmInputs:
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
    def _load(recording: Any, *, channel: str, start_s: float, window_s: float,
              notch_hz: float | None) -> tuple[Any, dict[str, Any] | None]:
        low_hz, high_hz = ANALYSIS_CONTRACT["bandpass_hz"]
        if hasattr(recording, "load_posterior_roi_spectrum"):
            spectrum, plan = recording.load_posterior_roi_spectrum(
                start_s=start_s, window_s=window_s, preferred_channel=channel,
                filter_low_hz=low_hz, filter_high_hz=high_hz,
                output_low_hz=1.0, output_high_hz=30.0, notch_hz=notch_hz,
            )
            return spectrum, plan.to_evidence()
        loader: Callable[..., Any] = getattr(recording, "load_spectrum")
        return loader(start_s=start_s, window_s=window_s, channels=[channel],
                      filter_low_hz=low_hz, filter_high_hz=high_hz,
                      output_low_hz=1.0, output_high_hz=30.0, notch_hz=notch_hz), None

    def execute_static(self, inputs: AlgorithmInputs, config: IapfConfig) -> AlgorithmResult:
        duration = config.end_s - config.start_s
        spectrum, roi_info = self._load(
            inputs.payload, channel=inputs.channel, start_s=config.start_s,
            window_s=duration, notch_hz=config.notch_hz,
        )
        return compute_iapf(
            spectrum,
            channel=inputs.channel,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": config.start_s, "end_s": config.start_s + duration},
            roi_info=roi_info,
        )

    def execute_dynamic(self, inputs: AlgorithmInputs, config: IapfConfig) -> IapfAlgorithmSeriesResult:
        policy = self.manifest.dynamic_policy
        window_s = config.window_s or policy.default_window_s
        step_s = config.step_s or policy.refresh_step_s
        frames = build_dynamic_analysis_frames(
            config.start_s,
            config.end_s,
            duration_s=inputs.duration_s,
            window_s=window_s,
            step_s=step_s,
            minimum_window_s=policy.minimum_window_s,
            allow_warmup=policy.allow_warmup,
        )
        if (
            callable(getattr(inputs.payload, "iter_batch_strict_spectra", None))
            and type(self)._load is IapfAlgorithm._load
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
            use_roi = hasattr(inputs.payload, "load_posterior_roi_spectrum")
            if use_roi:
                from app.services.analysis.batch_strict_spectral_source import resolve_batch_posterior_roi

                roi_plan = resolve_batch_posterior_roi(inputs.payload, inputs.channel)
                roi_info = roi_plan.to_evidence()
                channels = list(roi_plan.source_channels)
            else:
                roi_plan = None
                roi_info = None
                channels = [inputs.channel]

            def _eval_iapf(item: tuple[int, Any]) -> AlgorithmResult:
                global_w, spec_or_exc = item
                frame = frames[global_w]
                requested_range = {"start_s": frame.window_start_s, "end_s": frame.window_end_s}
                if isinstance(spec_or_exc, SpectralQualityGateError):
                    quality = dict(spec_or_exc.quality)
                    return AlgorithmResult(
                        value=None, unit="Hz", channel=inputs.channel,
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
                    )
                return compute_iapf(
                    spec_or_exc, channel=inputs.channel,
                    requested_range=requested_range, actual_range=requested_range,
                    roi_info=roi_info,
                )

            results = []
            for chunk in inputs.payload.iter_batch_strict_spectra(
                frame_bounds, channels=channels,
                filter_low_hz=low_hz, filter_high_hz=high_hz,
                output_low_hz=1.0, output_high_hz=30.0, notch_hz=config.notch_hz,
                posterior_roi_plan=roi_plan,
            ):
                chunk_items = []
                for local_w in range(chunk.stop_index - chunk.start_index):
                    global_w = chunk.start_index + local_w
                    s_sample, e_sample = frame_bounds[global_w]
                    try:
                        spec_obj: Any = chunk.build_window_estimate(local_w, s_sample, e_sample)
                    except SpectralQualityGateError as exc:
                        spec_obj = exc
                    chunk_items.append((global_w, spec_obj))
                if len(chunk_items) >= 8:
                    with ThreadPoolExecutor(max_workers=default_scientific_workers(), thread_name_prefix="iapf-fit") as pool:
                        results.extend(pool.map(_eval_iapf, chunk_items))
                else:
                    results.extend(_eval_iapf(item) for item in chunk_items)
                if inputs.execution_context is not None and hasattr(inputs.execution_context, "advance_completed"):
                    inputs.execution_context.advance_completed(chunk.stop_index - chunk.start_index)
        else:
            def execute_frame(frame: Any) -> AlgorithmResult:
                requested_range = {"start_s": frame.window_start_s, "end_s": frame.window_end_s}
                try:
                    spectrum, roi_info = self._load(
                        inputs.payload, channel=inputs.channel,
                        start_s=frame.window_start_s, window_s=frame.actual_window_s,
                        notch_hz=config.notch_hz,
                    )
                    return compute_iapf(
                        spectrum, channel=inputs.channel,
                        requested_range=requested_range, actual_range=requested_range,
                        roi_info=roi_info,
                    )
                except SpectralQualityGateError as exc:
                    # A rejected dynamic window is evidence for that point, not a
                    # reason to discard all later windows in the same recording.
                    quality = dict(exc.quality)
                    return AlgorithmResult(
                        value=None, unit="Hz", channel=inputs.channel,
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
                    )
            results = execute_ordered_frames(
                frames, execute_frame, inputs.execution_context,
                independent=self.windows_independent,
            )
        return IapfAlgorithmSeriesResult(
            values=[result.value for result in results],
            time_s=[frame.time_s for frame in frames],
            unit="Hz",
            channel=inputs.channel,
            windows=[{"start_s": frame.window_start_s, "end_s": frame.window_end_s} for frame in frames],
            quality=[result.quality for result in results],
            failures=[result.failure for result in results],
            states=["Rejected" if result.failure and result.quality == "gate_failed" else "Unavailable" if result.failure else frame.state for frame, result in zip(frames, results, strict=True)],
            point_evidence=[result.evidence for result in results],
            evidence={"points": len(results)},
            fit_diagnostics=[getattr(result, "fit_diagnostics", None) for result in results],
        )
