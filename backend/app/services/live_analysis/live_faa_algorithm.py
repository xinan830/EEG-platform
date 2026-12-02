"""Live paired-epoch FAA; the shared role source owns all preprocessing."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, PrivateAttr, field_validator, model_validator

from app.algorithms.faa.manifest import MANIFEST
from app.algorithms.faa import compute_faa
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.services.live_analysis.live_analysis_contracts import LiveWindowPlan
from app.services.live_analysis.live_electrode_source import prepare_live_electrode_signals
from app.services.live_analysis.live_recording_access import LiveRecordingAccessError, LiveRecordingAccessSession
from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
from app.services.recordings.sample_access_contract import SampleBlock


class LiveFaaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal["live-faa-config-v1"] = "live-faa-config-v1"
    channels: list[str] = Field(default_factory=list)
    window_s: float = Field(default=20., ge=11, le=60)
    step_s: float = Field(default=1., gt=0, le=60)
    notch_hz: float | None = 50.
    _formulas: list[dict[str, object]] = PrivateAttr(default_factory=list)
    _montage_revision: int = PrivateAttr(default=0)
    _generation: int = PrivateAttr(default=0)

    @field_validator("notch_hz")
    @classmethod
    def supported_notch(cls, value):
        if value is not None and value not in (50., 60.):
            raise ValueError("FAA notch must be null, 50 or 60 Hz")
        return value


class LiveFaaResult(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    type: Literal["live_faa_result"] = "live_faa_result"
    schema_version: Literal["live-faa-result-v1"] = "live-faa-result-v1"
    algorithm_id: Literal["faa"] = "faa"
    scientific_identity: Literal["official-faa-v3"] = "official-faa-v3"
    implementation_identity: Literal["faa-live-window-v1-shared-roles"] = "faa-live-window-v1-shared-roles"
    acquisition_session_id: str
    montage_revision: int = Field(ge=0)
    generation: int = Field(ge=0)
    state: Literal["ready", "unavailable"]
    channels: list[str] = Field(min_length=2, max_length=2)
    start_sample: int = Field(ge=0)
    end_sample: int = Field(gt=0)
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    time_s: float = Field(gt=0)
    value: float | None
    unit: Literal["dimensionless"] = "dimensionless"
    quality: Literal["clean", "gate_failed"]
    failure: dict[str, str] | None = None
    evidence: dict[str, JsonValue]
    provenance: dict[str, JsonValue]


    @model_validator(mode="after")
    def validate_current_window(self):
        if (self.end_sample <= self.start_sample or self.end_s <= self.start_s or self.time_s != self.end_s
                or any(not name.strip() for name in self.channels)
                or len(set(name.casefold() for name in self.channels)) != len(self.channels)):
            raise ValueError("LIVE_RESULT_RANGE_OR_SOURCE_INVALID")
        if ((self.state == "ready") != (self.value is not None)
                or self.quality != ("clean" if self.state == "ready" else "gate_failed")):
            raise ValueError("LIVE_FAA_STATE_INVALID")
        return self


class LiveFaaAlgorithm:
    algorithm_id = "faa"
    scientific_identity = MANIFEST.scientific_version
    implementation_identity = "faa-live-window-v1-shared-roles"
    handles_unavailable_samples = True

    def __init__(self, preprocessor: LiveScientificPreprocessingService | None = None):
        self._preprocessor = preprocessor or LiveScientificPreprocessingService()

    def configure(self, source: LiveRecordingAccessSession, config: dict[str, JsonValue]):
        requested = LiveFaaConfig.model_validate(config)
        if source.sampling_rate_hz <= 100 or (requested.notch_hz and requested.notch_hz >= source.sampling_rate_hz / 2):
            raise LiveRecordingAccessError("LIVE_FAA_NYQUIST_INVALID", "FAA 需要高于 100 Hz 且支持所选陷波的采样率。")
        revision, names, formulas = source.electrode_role_snapshot()
        try:
            lookup = {name.casefold(): name for name in names}
            selected = [lookup[name.casefold()] for name in requested.channels] if requested.channels else names
            plan = resolve_electrode_roles(selected, ("F3", "F4"), formulas=formulas)
        except (ValueError, KeyError) as exc:
            raise LiveRecordingAccessError("LIVE_FAA_ROLES_UNAVAILABLE", str(exc)) from exc
        requested.channels = list(plan.channels)
        requested._formulas, requested._montage_revision = formulas, revision
        return requested, LiveWindowPlan(plan.channels, round(requested.window_s * source.sampling_rate_hz),
                                         round(requested.step_s * source.sampling_rate_hz))

    def calculate(self, session_id: str, block: SampleBlock, config: BaseModel, session_first_sample: int):
        if not isinstance(config, LiveFaaConfig):
            raise LiveRecordingAccessError("LIVE_CONFIG_INVALID", "FAA 配置类型无效。")
        if getattr(block.source_identity, "montage_revision", None) != config._montage_revision:
            raise LiveRecordingAccessError("LIVE_MONTAGE_CHANGED", "导联修订号变化，请重启 FAA。")
        source = prepare_live_electrode_signals(self._preprocessor, session_id, block, roles=("F3", "F4"),
            formulas=config._formulas, notch_hz=config.notch_hz)
        report = compute_faa(source.role_signal("F3"), source.role_signal("F4"), source.sfreq_hz)
        start_s = (block.start_sample - session_first_sample) / source.sfreq_hz
        end_s = (block.end_sample - session_first_sample) / source.sfreq_hz
        valid = report["faa"] is not None
        return LiveFaaResult(acquisition_session_id=session_id, montage_revision=config._montage_revision, generation=config._generation,
            state="ready" if valid else "unavailable", channels=list(source.plan.channels),
            start_sample=block.start_sample, end_sample=block.end_sample, start_s=start_s, end_s=end_s, time_s=end_s,
            value=report["faa"], quality="clean" if valid else "gate_failed",
            failure=None if valid else {"code": "FAA_QUALITY_GATE_FAILED", "message": str(report["reason"])},
            evidence={"faa_evidence": {**report, "discard_s": 0., "duration_s": end_s - start_s,
                                      "analyzed_s": end_s - start_s, "source_channels": list(source.plan.channels)}},
            provenance={"scientific_pipeline": source.evidence, "offline_equivalent": False,
                        "preprocessing_scope": "window_local_zero_phase", "scope": "rolling_window"})
