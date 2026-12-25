from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import (
    AlgorithmConfigBase, AlgorithmExecutionSnapshot, AlgorithmFailure,
    AlgorithmInputs, AlgorithmResult, AlgorithmSeriesResult,
)
from app.algorithm_runtime.parameter_schema import AlgorithmParameter, ParameterOption, ParameterSchema
from app.algorithm_runtime.windows import build_dynamic_analysis_frames, controlled_frames
from app.scientific.primitives.spectral import default_scientific_workers
from app.scientific.contracts.types import SampleRange
from app.scientific.quality import SpectralQualityGateError
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.algorithms.spectral_snapshot import spectral_execution_snapshot
from app.algorithms.iapf.official import model_evidence

from .compute import compute_brainbeat
from .config import BrainbeatConfig, FZ_SOURCE_CHANNELS
from .manifest import MANIFEST
from .signal_source import load_brainbeat_spectrum
from .window import BrainbeatWindowCapability


class BrainbeatAlgorithm(BrainbeatWindowCapability):
    manifest = MANIFEST
    individualized = False
    windows_independent = True
    on_demand_default_enabled = True
    config_model = BrainbeatConfig

    def parameter_schema(self) -> ParameterSchema:
        return ParameterSchema(parameters=[
            AlgorithmParameter(key="channel", label_zh="Fz 来源通道", value_type="string", description_zh="选择用于前额 Theta 功率的原始通道。"),
            AlgorithmParameter(key="secondary_channel", label_zh="Pz 来源通道", value_type="string", description_zh="选择用于顶区 Alpha 功率的原始通道。"),
            AlgorithmParameter(key="mode", label_zh="分析模式", value_type="enum", options=[ParameterOption(value="static", label_zh="静态"), ParameterOption(value="dynamic", label_zh="动态")]),
            AlgorithmParameter(key="start_s", label_zh="分析开始", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="end_s", label_zh="分析结束", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="window_s", label_zh="动态分析窗口", value_type="number", unit="s", minimum=10, maximum=30, step=10, required=False),
            AlgorithmParameter(key="step_s", label_zh="刷新步长", value_type="number", unit="s", minimum=0.1, maximum=10, step=0.1, required=False),
        ])

    def requested_channels(self, config: AlgorithmConfigBase) -> list[str]:
        assert isinstance(config, BrainbeatConfig)
        return [config.channel, config.pz_channel]

    def execution_snapshot(self, config: AlgorithmConfigBase) -> AlgorithmExecutionSnapshot:
        low_hz, high_hz = ANALYSIS_CONTRACT["bandpass_hz"]
        snapshot = spectral_execution_snapshot(config, low_hz=low_hz, high_hz=high_hz, notch_hz=config.notch_hz)
        snapshot.window.update({"brainbeat_windows_are_independent": True, "cross_window_ema": False})
        snapshot.quality_rules.update({"required_channels": ["Fz", "Pz"], "iapf_required": self.individualized})
        snapshot.window["brainbeat_variant"] = "individualized" if self.individualized else "classic"
        if self.individualized:
            snapshot.quality_rules["iapf_model"] = model_evidence()
        return snapshot

    def resolve_inputs(self, recording: Any, config: BrainbeatConfig) -> AlgorithmInputs:
        labels = list(getattr(recording, "channel_names", getattr(recording, "channels", [])))
        lookup = {str(item).casefold(): str(item) for item in labels}
        if config.channel.casefold() not in lookup or config.pz_channel.casefold() not in lookup:
            raise ValueError("Brainbeat Fz/Pz source channel does not exist")
        fz_channel = lookup[config.channel.casefold()]
        pz_channel = lookup[config.pz_channel.casefold()]
        if fz_channel.casefold() not in FZ_SOURCE_CHANNELS:
            resolve = getattr(recording, "common_channel_sites", None)
            sites = resolve() if resolve else {}
            if (sites.get(fz_channel.casefold(), "").casefold() != "fz"
                    or sites.get(pz_channel.casefold(), "").casefold() != "pz"):
                raise ValueError("Brainbeat 需要经导联快照验证的同参考 Fz 和 Pz。")
        # Persist the recording's canonical spelling for the downstream loader;
        # role selection remains explicit and case-insensitive at the boundary.
        config.pz_channel = pz_channel
        return AlgorithmInputs(
            recording_id=str(getattr(recording, "id", getattr(recording, "recording_id", "unknown"))),
            channel=fz_channel, sfreq_hz=float(getattr(recording, "sfreq_hz", 1.0)),
            duration_s=float(getattr(recording, "duration_s", config.end_s)), payload=recording,
        )

    def execute_static(self, inputs: AlgorithmInputs, config: BrainbeatConfig) -> AlgorithmResult:
        spectrum = load_brainbeat_spectrum(
            inputs, fz_channel=inputs.channel, pz_channel=config.pz_channel,
            start_s=config.start_s, end_s=config.end_s,
            notch_hz=config.notch_hz,
        )
        iapf_spectrum, iapf_roi_info = self._load_iapf_roi(inputs, config, config.start_s, config.end_s)
        return compute_brainbeat(spectrum, fz_channel=inputs.channel, pz_channel=config.pz_channel,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": config.start_s, "end_s": config.end_s},
            individualized=self.individualized,
            iapf_spectrum=iapf_spectrum, iapf_roi_info=iapf_roi_info)

    def _load_iapf_roi(self, inputs: AlgorithmInputs, config: BrainbeatConfig,
                       start_s: float, end_s: float) -> tuple[Any, dict[str, Any] | None]:
        if not self.individualized or not hasattr(inputs.payload, "load_posterior_roi_spectrum"):
            return None, None
        spectrum, plan = inputs.payload.load_posterior_roi_spectrum(
            start_s=start_s, window_s=end_s - start_s,
            preferred_channel=config.pz_channel, notch_hz=config.notch_hz,
        )
        return spectrum, plan.to_evidence()

    def execute_dynamic(self, inputs: AlgorithmInputs, config: BrainbeatConfig) -> AlgorithmSeriesResult:
        window_s = config.window_s or self.manifest.dynamic_policy.default_window_s
        step_s = config.step_s or self.manifest.dynamic_policy.refresh_step_s
        frames = build_dynamic_analysis_frames(config.start_s, config.end_s, duration_s=inputs.duration_s,
            window_s=window_s, step_s=step_s, minimum_window_s=self.manifest.dynamic_policy.minimum_window_s,
            allow_warmup=self.manifest.dynamic_policy.allow_warmup)
        results: list[AlgorithmResult] = []
        if (
            callable(getattr(inputs.payload, "iter_batch_strict_spectra", None))
            and hasattr(inputs.payload, "load_spectral_source")
            and getattr(load_brainbeat_spectrum, "__module__", "") == "app.algorithms.brainbeat.signal_source"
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
                frame_bounds, channels=[inputs.channel, config.pz_channel],
                filter_low_hz=low_hz, filter_high_hz=high_hz,
                output_low_hz=1.0, output_high_hz=30.0, notch_hz=config.notch_hz,
                roles=("Fz", "Pz"),
            )
            use_roi = self.individualized and hasattr(inputs.payload, "load_posterior_roi_spectrum")
            if use_roi:
                from app.services.analysis.batch_strict_spectral_source import resolve_batch_posterior_roi

                roi_plan = resolve_batch_posterior_roi(inputs.payload, config.pz_channel)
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

            def _eval_brainbeat(item: tuple[int, Any, Any]) -> AlgorithmResult:
                global_w, spec_or_exc, roi_or_exc = item
                frame = frames[global_w]
                requested_range = {"start_s": frame.window_start_s, "end_s": frame.window_end_s}
                for exc in (spec_or_exc, roi_or_exc):
                    if isinstance(exc, SpectralQualityGateError):
                        quality = dict(exc.quality)
                        return AlgorithmResult(
                            value=None, unit="ratio", channel=f"{inputs.channel}/{config.pz_channel}",
                            requested_range=requested_range, actual_range=requested_range, quality="gate_failed",
                            failure=AlgorithmFailure(code="PSD_QUALITY_GATE_FAILED", message="当前 Brainbeat 动态窗口未通过 PSD 质量门", detail=quality),
                            evidence={"source_quality": quality, "spectral_evidence": dict(quality.get("evidence", {}))},
                        )
                return compute_brainbeat(
                    spec_or_exc, fz_channel=inputs.channel, pz_channel=config.pz_channel,
                    requested_range=requested_range, actual_range=requested_range,
                    individualized=self.individualized,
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
                    with ThreadPoolExecutor(max_workers=default_scientific_workers(), thread_name_prefix="brainbeat") as pool:
                        results.extend(pool.map(_eval_brainbeat, chunk_items))
                else:
                    results.extend(_eval_brainbeat(item) for item in chunk_items)
                if inputs.execution_context is not None and hasattr(inputs.execution_context, "advance_completed"):
                    inputs.execution_context.advance_completed(ch_chunk.stop_index - ch_chunk.start_index)
        else:
            for frame in controlled_frames(frames, inputs.execution_context):
                requested_range = {"start_s": frame.window_start_s, "end_s": frame.window_end_s}
                try:
                    spectrum = load_brainbeat_spectrum(
                        inputs, fz_channel=inputs.channel, pz_channel=config.pz_channel,
                        start_s=frame.window_start_s, end_s=frame.window_end_s,
                        notch_hz=config.notch_hz,
                    )
                    iapf_spectrum, iapf_roi_info = self._load_iapf_roi(
                        inputs, config, frame.window_start_s, frame.window_end_s,
                    )
                    results.append(compute_brainbeat(spectrum, fz_channel=inputs.channel, pz_channel=config.pz_channel,
                        requested_range=requested_range, actual_range=requested_range,
                        individualized=self.individualized,
                        iapf_spectrum=iapf_spectrum, iapf_roi_info=iapf_roi_info))
                except SpectralQualityGateError as exc:
                    quality = dict(exc.quality)
                    results.append(AlgorithmResult(value=None, unit="ratio", channel=f"{inputs.channel}/{config.pz_channel}",
                        requested_range=requested_range, actual_range=requested_range, quality="gate_failed",
                        failure=AlgorithmFailure(code="PSD_QUALITY_GATE_FAILED", message="当前 Brainbeat 动态窗口未通过 PSD 质量门", detail=quality),
                        evidence={"source_quality": quality, "spectral_evidence": dict(quality.get("evidence", {}))}))
        return AlgorithmSeriesResult(values=[item.value for item in results], time_s=[frame.time_s for frame in frames], unit="ratio",
            channel=f"{inputs.channel}/{config.pz_channel}", windows=[{"start_s": frame.window_start_s, "end_s": frame.window_end_s} for frame in frames],
            quality=[item.quality for item in results], failures=[item.failure for item in results],
            states=["Rejected" if item.quality == "gate_failed" else "Unavailable" if item.value is None else "Complete" for item in results], point_evidence=[item.evidence for item in results],
            evidence={"points": len(results), "independent_windows": True, "cross_window_ema": False})
