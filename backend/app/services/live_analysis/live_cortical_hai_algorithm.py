"""Typed live adapter for the same cortical/HAI core used by offline Runs."""

from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr, field_validator, model_validator
from app.algorithm_runtime.contracts import AlgorithmFailure

from app.algorithms.cortical_hai import ARRAY_UNITS, ROLES, compute_cortical_hai
from app.algorithms.cortical_hai.manifest import MANIFEST
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.services.live_analysis.live_analysis_contracts import LiveWindowPlan
from app.services.live_analysis.live_electrode_source import prepare_live_electrode_signals
from app.services.live_analysis.live_recording_access import LiveRecordingAccessError, LiveRecordingAccessSession
from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
from app.services.recordings.sample_access_contract import SampleBlock


class LiveCorticalHaiConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    schema_version: Literal["live-cortical-hai-config-v1"] = "live-cortical-hai-config-v1"
    channels: list[str] = Field(default_factory=list)
    window_s: Literal[30.0] = 30.
    step_s: Literal[5.0] = 5.
    notch_hz: float | None = 50.
    _formulas: list[dict[str, object]] = PrivateAttr(default_factory=list)
    _montage_revision: int = PrivateAttr(default=0)
    _generation: int = PrivateAttr(default=0)

    @field_validator("notch_hz")
    @classmethod
    def supported_notch(cls, value):
        if value is not None and value not in (50., 60.):
            raise ValueError("CORTICAL_HAI_NOTCH_INVALID: only null, 50 or 60 Hz")
        return value


class LiveCorticalHaiValues(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    aperiodic_exponent: list[float | None] = Field(min_length=4, max_length=4)
    aperiodic_offset: list[float | None] = Field(min_length=4, max_length=4)
    hai: list[float | None] = Field(min_length=3, max_length=3)
    clean_ratio: list[float | None] = Field(min_length=4, max_length=4)
    fit_r_squared: list[float | None] = Field(min_length=4, max_length=4)
    fit_error: list[float | None] = Field(min_length=4, max_length=4)


class LiveCorticalHaiResult(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    type: Literal["live_cortical_hai_result"] = "live_cortical_hai_result"
    schema_version: Literal["live-cortical-hai-result-v1"] = "live-cortical-hai-result-v1"
    algorithm_id: Literal["cortical_hai"] = "cortical_hai"
    scientific_identity: Literal["official-cortical-hai-v1"] = "official-cortical-hai-v1"
    implementation_identity: Literal["cortical-hai-live-window-v1"] = "cortical-hai-live-window-v1"
    acquisition_session_id: str
    montage_revision: int = Field(ge=0)
    generation: int = Field(ge=0)
    state: Literal["ready", "partial", "unavailable"]
    channels: list[str]
    start_sample: int = Field(ge=0)
    end_sample: int = Field(gt=0)
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    time_s: float = Field(gt=0)
    values: LiveCorticalHaiValues
    units: dict[str, str] = Field(default_factory=lambda: dict(ARRAY_UNITS))
    quality: Literal["clean", "partial", "gate_failed"]
    failures: dict[str, dict[str, str]]
    failure: AlgorithmFailure | None = None
    evidence: dict[str, JsonValue]
    provenance: dict[str, JsonValue]


    @model_validator(mode="after")
    def validate_current_window(self):
        if (self.end_sample <= self.start_sample or self.end_s <= self.start_s or self.time_s != self.end_s
                or any(not name.strip() for name in self.channels)
                or len(set(name.casefold() for name in self.channels)) != len(self.channels)):
            raise ValueError("LIVE_RESULT_RANGE_OR_SOURCE_INVALID")
        expected = {"ready": "clean", "partial": "partial", "unavailable": "gate_failed"}[self.state]
        if (len(self.channels) not in (3, 4) or self.quality != expected or self.units != ARRAY_UNITS
                or any(value is not None and not 0 <= value <= 1 for value in self.values.clean_ratio)
                or self.state == "unavailable" and any(value is not None for value in
                    self.values.hai + self.values.aperiodic_exponent + self.values.aperiodic_offset)):
            raise ValueError("LIVE_CORTICAL_HAI_STATE_OR_UNIT_INVALID")
        return self


class LiveCorticalHaiAlgorithm:
    algorithm_id = "cortical_hai"
    scientific_identity = MANIFEST.scientific_version
    implementation_identity = "cortical-hai-live-window-v1"
    handles_unavailable_samples = True

    def __init__(self, preprocessor: LiveScientificPreprocessingService | None = None):
        self._preprocessor = preprocessor or LiveScientificPreprocessingService()

    def configure(self, source: LiveRecordingAccessSession, config: dict[str, JsonValue]):
        requested = LiveCorticalHaiConfig.model_validate(config)
        if source.sampling_rate_hz <= 100:
            raise LiveRecordingAccessError("LIVE_CORTICAL_HAI_NYQUIST_INVALID", "皮质/快慢波需要高于 100 Hz 的采样率。")
        if requested.notch_hz is not None and requested.notch_hz >= source.sampling_rate_hz / 2:
            raise LiveRecordingAccessError("LIVE_CORTICAL_HAI_NOTCH_INVALID", "陷波必须低于奈奎斯特频率。")
        revision, names, formulas = source.electrode_role_snapshot()
        available = {name.casefold(): name for name in names}
        try:
            selected = [available[name.casefold()] for name in requested.channels] if requested.channels else names
            plan = resolve_electrode_roles(selected, ROLES, formulas=formulas)
        except (ValueError, KeyError) as exc:
            raise LiveRecordingAccessError("LIVE_CORTICAL_HAI_ROLES_UNAVAILABLE", str(exc)) from exc
        requested.channels = list(plan.source_channels)
        requested._formulas, requested._montage_revision = formulas, revision
        return requested, LiveWindowPlan(plan.source_channels, round(30 * source.sampling_rate_hz),
                                         round(5 * source.sampling_rate_hz))

    def calculate(self, session_id: str, block: SampleBlock, config: BaseModel, session_first_sample: int):
        if not isinstance(config, LiveCorticalHaiConfig):
            raise LiveRecordingAccessError("LIVE_CONFIG_INVALID", "皮质/快慢波配置类型无效。")
        if getattr(block.source_identity, "montage_revision", None) != config._montage_revision:
            raise LiveRecordingAccessError("LIVE_MONTAGE_CHANGED", "导联修订号已变化，请重启分析。")
        source = prepare_live_electrode_signals(
            self._preprocessor, session_id, block, roles=ROLES, formulas=config._formulas,
            notch_hz=config.notch_hz,
        )
        frame = compute_cortical_hai(source)
        end_s = (block.end_sample - session_first_sample) / block.sampling_rate_hz
        return LiveCorticalHaiResult(
            acquisition_session_id=session_id, montage_revision=config._montage_revision, generation=config._generation,
            state="ready" if frame.quality == "clean" else "partial" if frame.quality == "partial" else "unavailable",
            channels=list(source.plan.source_channels), start_sample=block.start_sample, end_sample=block.end_sample,
            start_s=(block.start_sample - session_first_sample) / block.sampling_rate_hz, end_s=end_s, time_s=end_s,
            values=LiveCorticalHaiValues(**{name: [float(value) if np.isfinite(value) else None for value in values]
                                         for name, values in frame.arrays.items()}),
            quality=frame.quality, failures=frame.failures, evidence=frame.evidence,
            failure=AlgorithmFailure(code="LIVE_CORTICAL_HAI_QUALITY_FAILED", message="部分或全部角色结果不可用。",
                                     detail=frame.failures) if frame.failures else None,
            provenance={"scientific_pipeline": frame.evidence["extensions"]["scientific_pipeline"],
                        "offline_equivalent": False, "preprocessing_scope": "window_local_zero_phase"},
        )
