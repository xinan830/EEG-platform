"""Shared full/static-last-frame/cursor orchestration; application owns replay storage."""

import numpy as np

from app.algorithm_runtime.contracts import (
    AlgorithmFailure, AlgorithmInputs, AlgorithmStructuredResult, AlgorithmStructuredSeriesResult, StructuredSeriesWindow,
)
from app.algorithm_runtime.on_demand import DynamicWindowResult
from app.algorithm_runtime.on_demand_planning import plan_policy_window
from app.algorithm_runtime.parameter_schema import AlgorithmParameter, ParameterSchema
from app.algorithms.iapf.compute import compute_iapf
from app.algorithms.iapf.official import model_evidence
from app.algorithms.iapf.runner import IapfAlgorithm
from app.algorithms.spectral_snapshot import spectral_execution_snapshot
from app.scientific.individualized_state import IndividualizedMetricState
from app.scientific.quality import SpectralQualityGateError
from .config import IndividualizedConfig
from .frame import compute_frame, frame_arrays, frame_quality
from .manifest import METRIC_FIELDS
from .spectrum import ROLES


class IndividualizedAlgorithm:
    config_model = IndividualizedConfig
    on_demand_default_enabled = True
    window_policy_version = "individualized-4s-1s-stateful-v1"

    def parameter_schema(self):
        return ParameterSchema(parameters=[
            AlgorithmParameter(key="channels", label_zh="角色来源快照", value_type="string_list"),
            AlgorithmParameter(key="start_s", label_zh="分析开始", value_type="number", unit="s", minimum=0),
            AlgorithmParameter(key="end_s", label_zh="分析结束", value_type="number", unit="s", minimum=0),
        ])

    def requested_channels(self, config):
        return list(config.channels)

    def execution_snapshot(self, config):
        snapshot = spectral_execution_snapshot(config, notch_hz=config.notch_hz)
        snapshot.window.update({"state_schema": "individualized-state-v1", "canonical_grid": "4s/1s",
                                "reset_origin_s": config.start_s, "cross_window_state": True,
                                "welch_segment_s": 2.})
        snapshot.quality_rules = {"iapf_dependency": model_evidence(), "lock_candidates": 3,
                                       "lock_window_s": 30., "lock_step_s": 5., "welch_segment_s": 2.,
                                       "non_finite_per_role": True,
                                       "amplitude_gate_uv": 150. if self.manifest.algorithm_id == "brainbeat_individualized" else None}
        return snapshot

    def resolve_inputs(self, recording, config):
        available = {name.casefold() for name in recording.channel_names}
        if any(name.casefold() not in available for name in config.channels) or recording.sfreq_hz <= 100:
            raise ValueError("INDIVIDUALIZED_SOURCE_INVALID")
        if not callable(getattr(recording, "load_electrode_signals", None)):
            raise ValueError("INDIVIDUALIZED_PREPARED_SOURCE_REQUIRED")
        if config.end_s > recording.duration_s + 1. / recording.sfreq_hz:
            raise ValueError("INDIVIDUALIZED_RANGE_EXCEEDS_RECORDING")
        return AlgorithmInputs(recording_id=recording.id, channel=config.channel, channels=tuple(config.channels),
                               sfreq_hz=recording.sfreq_hz, duration_s=recording.duration_s, payload=recording)

    @staticmethod
    def _grid(inputs, config):
        sfreq = inputs.sfreq_hz
        origin, end = int(np.floor(config.start_s * sfreq)), int(np.floor(min(config.end_s, inputs.duration_s) * sfreq))
        window, step = round(4 * sfreq), round(sfreq)
        return origin, window, step, (end - origin - window) // step

    def _advance(self, inputs, config, state, index):
        origin, window, step, _ = self._grid(inputs, config)
        endpoint, sfreq = origin + window + index * step, inputs.sfreq_hz
        control = inputs.execution_context
        if control:
            control.window_started()
        candidate = origin + round(30 * sfreq) if state.iapf.last_attempt_sample is None else state.iapf.last_attempt_sample + round(5 * sfreq)
        while candidate <= endpoint and state.iapf.global_hz is None:
            if control:
                control.check_cancelled()
            try:
                spectrum, roi = IapfAlgorithm._load(inputs.payload, channel=config.channel,
                    start_s=(candidate - round(30 * sfreq)) / sfreq, window_s=round(30 * sfreq) / sfreq,
                    notch_hz=config.notch_hz)
                result = compute_iapf(spectrum, channel=config.channel, include_diagnostics=False, roi_info=roi,
                                      requested_range={"start_s": (candidate - round(30 * sfreq)) / sfreq, "end_s": candidate / sfreq})
                value = result.value if result.quality == "clean" and result.failure is None else None
            except SpectralQualityGateError:
                value = None
            if state.iapf.observe(candidate, value, origin_sample=origin, sfreq_hz=sfreq):
                state.reset_history()
            candidate += round(5 * sfreq)
        source = inputs.payload.load_electrode_signals(roles=ROLES, channels=config.channels,
            start_s=(endpoint - window) / sfreq, window_s=window / sfreq, notch_hz=config.notch_hz)
        if (source.start_sample, source.end_sample) != (endpoint - window, endpoint):
            raise ValueError("INDIVIDUALIZED_SOURCE_GRID_MISMATCH")
        frame, evidence = compute_frame(self.manifest.algorithm_id, source, state)
        evidence["extensions"]["individualized_state"]["iapf_dependency"] = model_evidence()
        if control:
            control.window_completed()
        quality = frame_quality(frame)
        failure = (AlgorithmFailure(code="INDIVIDUALIZED_NOT_READY", message="当前窗口部分或全部指标尚未就绪。",
                                    detail={"states": frame.states}) if quality != "clean" else None)
        return AlgorithmStructuredResult(
            output_kind="algorithm_group", channel_order=list(inputs.channels), axes={"time_s": np.asarray([endpoint / sfreq])},
            axis_units={"time_s": "s"}, arrays=frame_arrays(frame), array_units=self._units(),
            requested_range={"start_s": (endpoint - window) / sfreq, "end_s": endpoint / sfreq},
            actual_range={"start_s": (endpoint - window) / sfreq, "end_s": endpoint / sfreq},
            quality=quality, failure=failure, evidence=evidence,
        )

    def _units(self):
        unit = "score_0_100" if self.manifest.algorithm_id == "meditation_feedback" else "ratio"
        return {name: unit for name in METRIC_FIELDS[self.manifest.algorithm_id]}

    def _replay(self, inputs, config, target, *, collect=False, check_cancelled=None):
        origin, window, step, last = self._grid(inputs, config)
        if target < 0 or target > last:
            raise ValueError("INDIVIDUALIZED_REPLAY_TARGET_INVALID")
        check = check_cancelled or (inputs.execution_context.check_cancelled if inputs.execution_context else lambda: None)
        snapshot = self.execution_snapshot(config).model_dump(mode="json")
        snapshot["window"]["mode"] = "canonical_replay"
        snapshot["window"]["alignment"] = "window_end"
        snapshot["window"]["dynamic_window_s"], snapshot["window"]["refresh_step_s"] = 4., 1.
        identity = {"source": inputs.payload.individualized_source_identity(),
                    "config": config.model_dump(mode="json", exclude={"mode"}),
                    "sfreq_hz": inputs.sfreq_hz, "origin": origin, "window": window, "step": step,
                    "scientific_version": self.manifest.scientific_version,
                    "implementation_identity": self.manifest.implementation_identity,
                    "snapshot": snapshot,
                    "state_schema": "individualized-state-v1", "iapf": model_evidence()}
        results = []
        def advance(state, index):
            result = self._advance(inputs, config, state, index)
            if collect:
                results.append(result)
            return result
        result, _ = inputs.payload.replay_individualized(identity, target, IndividualizedMetricState(origin_sample=origin), advance,
            check_cancelled=check, restore=not collect,
            validate_checkpoint=lambda state, index: state.origin_sample == origin and state.processed_endpoint == origin + window + index * step)
        return results if collect else result

    def execute_static(self, inputs, config):
        result = self._replay(inputs, config, self._grid(inputs, config)[3])
        result.requested_range = {"start_s": config.start_s, "end_s": config.end_s}
        return result

    def execute_dynamic(self, inputs, config):
        results = self._replay(inputs, config, self._grid(inputs, config)[3], collect=True)
        windows = [StructuredSeriesWindow(
            start_sample=round(result.actual_range["start_s"] * inputs.sfreq_hz),
            end_sample=round(result.actual_range["end_s"] * inputs.sfreq_hz), **result.actual_range,
            state="Complete" if result.quality in ("clean", "partial") else "Unavailable",
            quality=result.quality, failure=result.failure, evidence=result.evidence,
            provenance={"scientific_pipeline": result.evidence["extensions"]["scientific_pipeline"]},
        ) for result in results]
        quality = "clean" if all(result.quality == "clean" for result in results) else "partial" if any(
            np.isfinite(values).any() for result in results for values in result.arrays.values()) else results[-1].quality
        return AlgorithmStructuredSeriesResult(
            output_kind="algorithm_group", channel_order=list(inputs.channels),
            axes={"time_s": np.asarray([window.end_s for window in windows])}, axis_units={"time_s": "s"},
            arrays={name: np.stack([result.arrays[name] for result in results]) for name in self._units()}, array_units=self._units(),
            windows=windows, requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": windows[0].start_s, "end_s": windows[-1].end_s},
            quality=quality, failure=results[-1].failure if quality not in ("clean", "partial") else None, evidence=results[-1].evidence)

    def can_execute_window(self, config):
        return isinstance(config, IndividualizedConfig) and config.mode == "dynamic"

    def plan_window(self, inputs, config, cursor_sample, session_identity):
        plan = plan_policy_window(inputs, config, cursor_sample, session_identity, self.manifest.dynamic_policy)
        origin, window, step, _ = self._grid(inputs, config)
        if plan.state != "planned":
            return plan
        index = (plan.end_sample - origin - window) // step
        endpoint = origin + window + index * step
        return plan.model_copy(update={"start_sample": endpoint - window, "end_sample": endpoint,
            "start_s": (endpoint - window) / inputs.sfreq_hz, "end_s": endpoint / inputs.sfreq_hz,
            "context_start_sample": origin, "context_end_sample": endpoint, "replay_window_count": index + 1})

    def execute_window(self, inputs, config, plan, identity, check_cancelled=None):
        if plan.state != "planned":
            return DynamicWindowResult(identity=identity, state="insufficient_data", output_kind="algorithm_group",
                quality="insufficient_data", failure={"code": "INDIVIDUALIZED_INSUFFICIENT_DATA", "message": plan.reason})
        result = self._replay(inputs, config, plan.replay_window_count - 1, check_cancelled=check_cancelled)
        return DynamicWindowResult(identity=identity, state="ready" if result.quality in ("clean", "partial") else "unavailable",
            output_kind=result.output_kind, axes=result.axes, axis_units=result.axis_units, arrays=result.arrays,
            array_units=result.array_units, quality=result.quality, failure=result.failure.model_dump() if result.failure else None,
            evidence=result.evidence, provenance=dict(result.evidence["extensions"]))

    @staticmethod
    def project_provenance(official):
        return {"extensions": [{"kind": name, "data": official[name]} for name in
                               ("scientific_pipeline", "individualized_state") if official.get(name)]}
