"""Typed stateful live metrics, advanced serially on retained sample frames."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr, field_validator, model_validator

from app.algorithms.individualized.frame import compute_frame, frame_quality
from app.algorithms.individualized.manifest import METRIC_FIELDS, metric_manifest
from app.algorithms.individualized.spectrum import ROLES
from app.algorithms.iapf import model_evidence
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.scientific.individualized_state import IndividualizedMetricState
from .live_analysis_contracts import LiveWindowPlan
from .live_electrode_source import prepare_live_electrode_signals
from .live_recording_access import LiveRecordingAccessError


class LiveIndividualizedConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal["live-individualized-config-v1"] = "live-individualized-config-v1"
    channels: list[str] = Field(default_factory=list)
    window_s: Literal[4.0] = 4.
    step_s: Literal[1.0] = 1.
    notch_hz: float | None = 50.
    _formulas: list[dict] = PrivateAttr(default_factory=list)
    _montage_revision: int = PrivateAttr(default=0)
    _state: IndividualizedMetricState | None = PrivateAttr(default=None)
    _generation: int = PrivateAttr(default=0)

    @field_validator("notch_hz")
    @classmethod
    def supported_notch(cls, value):
        if value not in (None, 50., 60.):
            raise ValueError("INDIVIDUALIZED_NOTCH_INVALID")
        return value


class LiveMetricSeriesResult(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    type: Literal["live_metric_series_result"] = "live_metric_series_result"
    schema_version: Literal["live-metric-series-v1"] = "live-metric-series-v1"
    acquisition_session_id: str
    algorithm_id: Literal["meditation_feedback", "brainbeat_individualized", "fatigue_index"]
    scientific_identity: str
    implementation_identity: str
    montage_revision: int = Field(ge=0)
    generation: int = Field(ge=0)
    state_epoch: int = Field(ge=0)
    state: Literal["ready", "partial", "unavailable"]
    channels: list[str]
    start_sample: int = Field(ge=0)
    end_sample: int = Field(gt=0)
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    time_s: float = Field(gt=0)
    values: dict[str, float | None]
    units: dict[str, str]
    series_states: dict[str, str]
    quality: str
    evidence: dict[str, JsonValue]
    provenance: dict[str, JsonValue]
    failure: dict[str, JsonValue] | None = None

    @model_validator(mode="after")
    def finite_current_series(self):
        fields = set(METRIC_FIELDS[self.algorithm_id])
        if (set(self.values) != fields or set(self.units) != fields or set(self.series_states) != fields
                or self.end_sample <= self.start_sample or self.end_s <= self.start_s or self.time_s != self.end_s):
            raise ValueError("LIVE_METRIC_SERIES_CONTRACT_INVALID")
        expected = "score_0_100" if self.algorithm_id == "meditation_feedback" else "ratio"
        if any(unit != expected for unit in self.units.values()):
            raise ValueError("LIVE_METRIC_UNIT_INVALID")
        if any(value is not None and (value < 0 or expected == "score_0_100" and value > 100)
               for value in self.values.values()):
            raise ValueError("LIVE_METRIC_RANGE_INVALID")
        if (len(self.channels) not in (3, 4) or any(not name.strip() for name in self.channels)
                or len(set(name.casefold() for name in self.channels)) != len(self.channels)
                or self.scientific_identity != metric_manifest(self.algorithm_id).scientific_version
                or self.implementation_identity != f"{self.algorithm_id.replace('_', '-')}-live-window-v1"):
            raise ValueError("LIVE_METRIC_IDENTITY_INVALID")
        state = self.evidence.get("extensions", {}).get("individualized_state", {})
        ready = sum(value is not None for value in self.values.values())
        expected_state = "ready" if ready == len(fields) else "partial" if ready else "unavailable"
        if (self.state != expected_state or state.get("generation") != self.state_epoch
                or state.get("states") != self.series_states
                or any((value is not None) != (self.series_states[name] == "ready") for name, value in self.values.items())
                or ready and state.get("iapf_locked") is not True):
            raise ValueError("LIVE_METRIC_STATE_INVALID")
        return self


class LiveIndividualizedAlgorithm:
    requires_serial_frames = True
    handles_unavailable_samples = True

    def __init__(self, algorithm_id, preprocessor, lock_owner):
        self.manifest = metric_manifest(algorithm_id)
        self.algorithm_id = algorithm_id
        self.scientific_identity = self.manifest.scientific_version
        self.implementation_identity = f"{algorithm_id.replace('_', '-')}-live-window-v1"
        self._preprocessor, self._lock_owner = preprocessor, lock_owner

    def configure(self, source, config):
        requested = LiveIndividualizedConfig.model_validate(config)
        if source.sampling_rate_hz <= 100 or (requested.notch_hz is not None and requested.notch_hz >= source.sampling_rate_hz / 2):
            raise LiveRecordingAccessError("LIVE_INDIVIDUALIZED_NYQUIST_INVALID", "采样率或陷波不符合共享科学契约。")
        revision, names, formulas = source.electrode_role_snapshot()
        available = {name.casefold(): name for name in names}
        try:
            selected = [available[name.casefold()] for name in requested.channels] if requested.channels else names
            plan = resolve_electrode_roles(selected, ROLES, formulas=formulas)
        except (ValueError, KeyError) as exc:
            raise LiveRecordingAccessError("LIVE_INDIVIDUALIZED_ROLES_UNAVAILABLE", str(exc)) from exc
        requested.channels, requested._formulas, requested._montage_revision = list(plan.source_channels), formulas, revision
        return requested, LiveWindowPlan(plan.source_channels, round(4 * source.sampling_rate_hz), round(source.sampling_rate_hz))

    def calculate_from_source(self, source, block, config, session_first_sample):
        if block.source_identity.montage_revision != config._montage_revision:
            raise LiveRecordingAccessError("LIVE_MONTAGE_CHANGED", "导联修订号已变化，请重启分析。")
        sfreq, endpoint = block.sampling_rate_hz, block.end_sample
        state = config._state
        if state is None:
            state = IndividualizedMetricState(origin_sample=block.start_sample, generation=config._generation)
            if block.start_sample > session_first_sample:
                state.discontinuities = 1
            config._state = state
        elif state.processed_endpoint is not None and endpoint != state.processed_endpoint + round(sfreq):
            state.discontinuity(block.start_sample)
        relevant_gap = any(interval.reason != "missing_value" and (not interval.channels or
            set(name.casefold() for name in interval.channels).intersection(name.casefold() for name in config.channels))
            for interval in block.unavailable_intervals)
        if relevant_gap:
            state.discontinuity(endpoint)
        elif block.start_sample >= state.origin_sample:
            dependency = self._lock_owner.through(source, origin_sample=state.origin_sample, endpoint=endpoint, notch_hz=config.notch_hz)
            if state.iapf.global_hz is None and dependency.global_hz is not None:
                state.reset_history()
            state.iapf = dependency
        prepared = prepare_live_electrode_signals(self._preprocessor, source.identity.acquisition_session_id, block,
            roles=ROLES, formulas=config._formulas, notch_hz=config.notch_hz)
        frame, evidence = compute_frame(self.algorithm_id, prepared, state)
        quality = frame_quality(frame)
        evidence["extensions"]["individualized_state"]["iapf_dependency"] = model_evidence()
        return LiveMetricSeriesResult(
            acquisition_session_id=source.identity.acquisition_session_id, algorithm_id=self.algorithm_id,
            scientific_identity=self.scientific_identity, implementation_identity=self.implementation_identity,
            montage_revision=config._montage_revision, generation=config._generation, state_epoch=state.generation,
            state="ready" if quality == "clean" else "partial" if quality == "partial" else "unavailable",
            channels=config.channels, start_sample=block.start_sample, end_sample=endpoint,
            start_s=(block.start_sample - session_first_sample) / sfreq, end_s=(endpoint - session_first_sample) / sfreq,
            time_s=(endpoint - session_first_sample) / sfreq, values=frame.values,
            units={name: "score_0_100" if self.algorithm_id == "meditation_feedback" else "ratio" for name in frame.values},
            series_states=frame.states, quality=quality, evidence=evidence,
            provenance={"scientific_pipeline": evidence["extensions"]["scientific_pipeline"],
                        "offline_equivalent": False, "preprocessing_scope": "window_local_zero_phase"},
            failure={"code": "LIVE_INDIVIDUALIZED_NOT_READY", "message": "当前窗口部分或全部指标尚未就绪。"} if quality != "clean" else None)
