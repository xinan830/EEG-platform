"""Official cortical/HAI orchestration using the shared prepared role source."""

from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import (
    AlgorithmFailure, AlgorithmInputs, AlgorithmStructuredResult,
    AlgorithmStructuredSeriesResult, StructuredSeriesWindow,
)
from app.algorithm_runtime.parameter_schema import AlgorithmParameter, ParameterSchema
from app.algorithm_runtime.windows import build_dynamic_analysis_frames, controlled_frames
from app.algorithms.spectral_snapshot import spectral_execution_snapshot
from .compute import ARRAY_UNITS, ROLES, compute_cortical_hai
from .config import CorticalHaiConfig
from .manifest import MANIFEST
from .window import CorticalHaiWindowCapability


def frame_failure(frame):
    return (AlgorithmFailure(code="CORTICAL_HAI_QUALITY_GATE_FAILED", message="当前窗口没有可用的皮质或 HAI 结果。",
                             detail=frame.failures) if frame.quality == "gate_failed" else None)


def frame_axes(end_s: float) -> dict[str, np.ndarray]:
    return {"time_s": np.asarray([end_s]), "role_index": np.arange(3, dtype=float),
            "fit_index": np.arange(4, dtype=float)}


AXIS_UNITS = {"time_s": "s", "role_index": "index", "fit_index": "index"}


class CorticalHaiAlgorithm(CorticalHaiWindowCapability):
    manifest = MANIFEST
    config_model = CorticalHaiConfig
    on_demand_default_enabled = True

    def parameter_schema(self) -> ParameterSchema:
        return ParameterSchema(parameters=[
            AlgorithmParameter(key="channels", label_zh="角色来源快照", value_type="string_list"),
            AlgorithmParameter(key="channel", label_zh="首个来源", value_type="string", required=False),
            AlgorithmParameter(key="start_s", label_zh="开始时间", value_type="number", unit="s", minimum=0),
            AlgorithmParameter(key="end_s", label_zh="结束时间", value_type="number", unit="s", minimum=0),
        ])

    def requested_channels(self, config: CorticalHaiConfig) -> list[str]:
        return list(config.channels)

    def execution_snapshot(self, config: CorticalHaiConfig):
        snapshot = spectral_execution_snapshot(config, notch_hz=config.notch_hz)
        snapshot.quality_rules = {"artifact_peak_uv": 150., "artifact_window_s": 2.,
                                  "minimum_clean_span_s": 4., "minimum_clean_time_ratio": .75,
                                  "per_role": True, "pooled_common_support": True}
        return snapshot

    def resolve_inputs(self, recording: Any, config: CorticalHaiConfig) -> AlgorithmInputs:
        available = {name.casefold(): name for name in recording.channel_names}
        if any(name.casefold() not in available for name in config.channels):
            raise ValueError("CORTICAL_HAI_CHANNELS_INVALID: selected source not found")
        if recording.sfreq_hz <= 100:
            raise ValueError("CORTICAL_HAI_NYQUIST_INVALID: sampling rate must exceed 100 Hz")
        if not callable(getattr(recording, "load_electrode_signals", None)):
            raise ValueError("CORTICAL_HAI_SOURCE_REQUIRED: shared prepared electrode source required")
        return AlgorithmInputs(recording_id=recording.id, channel=config.channel, channels=tuple(config.channels),
                               sfreq_hz=recording.sfreq_hz, duration_s=recording.duration_s, payload=recording)

    def _frame(self, inputs, config, start_s, end_s):
        source = inputs.payload.load_electrode_signals(
            roles=ROLES, channels=config.channels, start_s=start_s, window_s=end_s - start_s,
            notch_hz=config.notch_hz,
        )
        return compute_cortical_hai(source), source

    def execute_static(self, inputs: AlgorithmInputs, config: CorticalHaiConfig) -> AlgorithmStructuredResult:
        frame, source = self._frame(inputs, config, config.start_s, config.end_s)
        return AlgorithmStructuredResult(
            output_kind="algorithm_group", channel_order=list(inputs.channels),
            axes=frame_axes(source.end_sample / source.sfreq_hz), axis_units=AXIS_UNITS,
            arrays=frame.arrays, array_units=ARRAY_UNITS,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": source.start_sample / source.sfreq_hz, "end_s": source.end_sample / source.sfreq_hz},
            quality=frame.quality, failure=frame_failure(frame), evidence=frame.evidence,
        )

    def execute_dynamic(self, inputs: AlgorithmInputs, config: CorticalHaiConfig) -> AlgorithmStructuredSeriesResult:
        policy = self.manifest.dynamic_policy
        frames = build_dynamic_analysis_frames(
            config.start_s, config.end_s, duration_s=inputs.duration_s,
            window_s=config.window_s or policy.default_window_s,
            step_s=config.step_s or policy.refresh_step_s, minimum_window_s=policy.minimum_window_s,
            allow_warmup=False,
        )
        if not frames:
            raise ValueError("CORTICAL_HAI_RANGE_INVALID: no complete dynamic window")
        windows, results, times = [], [], []
        for planned in controlled_frames(frames, inputs.execution_context):
            result, source = self._frame(inputs, config, planned.window_start_s, planned.window_end_s)
            start_s, end_s = source.start_sample / source.sfreq_hz, source.end_sample / source.sfreq_hz
            windows.append(StructuredSeriesWindow(
                start_sample=source.start_sample, end_sample=source.end_sample, start_s=start_s, end_s=end_s,
                state="Rejected" if result.quality == "gate_failed" else "Complete",
                quality=result.quality, failure=frame_failure(result), evidence=result.evidence,
                provenance={"scientific_pipeline": result.evidence["extensions"]["scientific_pipeline"]},
            ))
            results.append(result)
            times.append(end_s)
        all_failed = all(result.quality == "gate_failed" for result in results)
        return AlgorithmStructuredSeriesResult(
            output_kind="algorithm_group", channel_order=list(inputs.channels),
            axes={**frame_axes(times[-1]), "time_s": np.asarray(times)}, axis_units=AXIS_UNITS,
            arrays={name: np.stack([result.arrays[name] for result in results]) for name in ARRAY_UNITS},
            array_units=ARRAY_UNITS, windows=windows,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": windows[0].start_s, "end_s": windows[-1].end_s},
            quality="gate_failed" if all_failed else "clean" if all(r.quality == "clean" for r in results) else "partial",
            failure=frame_failure(results[-1]) if all_failed else None,
            evidence=results[-1].evidence,
        )

    @staticmethod
    def project_provenance(official: dict[str, Any]) -> dict[str, Any]:
        pipeline = official.get("scientific_pipeline")
        return {"extensions": [{"kind": "scientific_pipeline", "data": pipeline}]} if pipeline else {}
