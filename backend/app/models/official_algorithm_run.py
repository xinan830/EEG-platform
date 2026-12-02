"""Validated configuration for executable official composite algorithms."""

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.models.analysis_config import AnalysisTimeRange, OfflinePreprocessingRequest


OfficialAlgorithmId = Literal[
    "iapf", "theta_beta", "rbp", "faa", "brainbeat", "brainbeat_individualized", "peak_frequency", "band_ratio", "psd", "stft",
    "cortical_hai", "meditation_feedback", "fatigue_index",
]


class OfficialAlgorithmRunConfig(BaseModel):
    algorithm_id: OfficialAlgorithmId
    scientific_version: str | None = Field(default=None, min_length=1, max_length=160)
    time: AnalysisTimeRange
    channel: str | None = Field(default=None, min_length=1, max_length=160)
    channels: list[str] | None = None
    f4_channel: str | None = Field(default=None, min_length=1, max_length=160)
    secondary_channel: str | None = Field(default=None, min_length=1, max_length=160)
    tertiary_channel: str | None = Field(default=None, min_length=1, max_length=160)
    fourth_channel: str | None = Field(default=None, min_length=1, max_length=160)
    fifth_channel: str | None = Field(default=None, min_length=1, max_length=160)
    frequency_mode: Literal["standard", "individualized"] = "standard"
    mode: Literal["static", "dynamic"] = "static"
    dynamic_window_s: float = Field(default=10, gt=0)
    refresh_step_s: float = Field(default=1, gt=0)
    low_hz: float | None = Field(default=1.0, ge=0)
    high_hz: float | None = Field(default=50.0, ge=0)
    notch_hz: float | None = Field(default=50.0)
    discard_s: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    numerator_low_hz: float | None = Field(default=None, ge=0)
    numerator_high_hz: float | None = Field(default=None, ge=0)
    denominator_low_hz: float | None = Field(default=None, ge=0)
    denominator_high_hz: float | None = Field(default=None, ge=0)
    analysis_montage_id: str | None = Field(default=None, min_length=1, max_length=160)
    analysis_montage_revision: str | None = Field(default=None, min_length=1, max_length=160)
    analysis_montage_fingerprint: str | None = Field(default=None, min_length=1, max_length=160)
    analysis_montage_outputs: list[dict[str, str]] | None = None
    preprocessing: OfflinePreprocessingRequest | None = None

    @model_validator(mode="before")
    @classmethod
    def apply_algorithm_dynamic_default(cls, values: Any) -> Any:
        if isinstance(values, dict) and values.get("mode", "static") == "dynamic":
            algorithm_id = values.get("algorithm_id")
            default_window = {"iapf": 30, "cortical_hai": 30, "theta_beta": 20, "faa": 20,
                              "brainbeat": 20, "brainbeat_individualized": 4,
                              "meditation_feedback": 4, "fatigue_index": 4}.get(algorithm_id)
            if default_window is None:
                return values
            values = dict(values)
            values.setdefault("dynamic_window_s", default_window)
            if algorithm_id in {"iapf", "cortical_hai"}:
                values.setdefault("refresh_step_s", 5.0)
        return values

    @model_validator(mode="after")
    def validate_contract(self) -> "OfficialAlgorithmRunConfig":
        if self.discard_s and self.algorithm_id != "faa":
            raise ValueError("discard_s is supported only by FAA")
        if self.algorithm_id in {"cortical_hai", "brainbeat_individualized", "meditation_feedback", "fatigue_index"}:
            selected = [name.strip() for name in self.channels or []]
            if (len(selected) not in (3, 4) or any(not name for name in selected)
                    or len({name.casefold() for name in selected}) != len(selected)):
                raise ValueError(f"{self.algorithm_id} requires 3 or 4 unique nonempty source channels")
            self.channels, self.channel = selected, selected[0]
            if (self.low_hz, self.high_hz) != (1., 50.):
                raise ValueError("Standalone role metrics use shared fixed 1–50 Hz preprocessing")
        elif self.algorithm_id == "faa":
            if not self.channel or not self.f4_channel:
                raise ValueError("FAA requires explicit F3 and F4 source channels")
            if self.channel.casefold() == self.f4_channel.casefold():
                raise ValueError("FAA F3 and F4 source channels must be different")
            if (self.low_hz, self.high_hz) != (1., 50.):
                raise ValueError("FAA uses the shared fixed 1–50 Hz preprocessing contract")
            if self.discard_s >= self.time.end_s - self.time.start_s:
                raise ValueError("FAA discard must leave a nonempty requested range")
            if self.mode == "dynamic" and self.discard_s >= self.dynamic_window_s:
                raise ValueError("FAA discard must leave samples in each dynamic window")
        elif self.algorithm_id == "brainbeat":
            if not self.channel or not self.secondary_channel:
                raise ValueError("Brainbeat requires explicit Fz and Pz source channels")
            if self.channel.casefold() == self.secondary_channel.casefold():
                raise ValueError("Brainbeat Fz and Pz source channels must be different")
        elif not self.channel and not (self.algorithm_id == "psd" and self.channels):
            raise ValueError(f"{self.algorithm_id} requires an analysis channel")
        if self.algorithm_id == "psd":
            if not self.channels:
                raise ValueError("psd requires an explicit ordered channels list")
            normalized = [item.strip() for item in self.channels]
            folded = [item.casefold() for item in normalized]
            if any(not item for item in normalized) or len(folded) != len(set(folded)):
                raise ValueError("psd channels must be non-empty and unique")
            self.channels = normalized
            if self.channel is not None:
                raise ValueError("psd uses channels; channel is not supported")
        if self.algorithm_id == "rbp" and self.channels is not None:
            normalized = []
            seen = set()
            for value in self.channels:
                item = value.strip()
                if not item or item.casefold() in seen:
                    raise ValueError("RBP channels must be non-empty and unique")
                normalized.append(item)
                seen.add(item.casefold())
            if not normalized:
                raise ValueError("RBP channels cannot be empty")
            self.channels = normalized
        if self.algorithm_id in {"peak_frequency", "psd", "stft", "faa"}:
            if self.low_hz is None or self.high_hz is None:
                raise ValueError(f"{self.algorithm_id} requires low_hz and high_hz")
            if self.high_hz <= self.low_hz:
                raise ValueError(f"{self.algorithm_id} frequency range must satisfy high_hz > low_hz")
            if self.algorithm_id in {"psd", "stft", "faa"} and self.low_hz <= 0.0:
                raise ValueError(f"{self.algorithm_id} high-pass frequency must be greater than zero")
        if self.notch_hz == 0:
            self.notch_hz = None
        if self.notch_hz is not None and self.notch_hz not in (50.0, 60.0):
            raise ValueError("notch_hz must be null, 50, or 60")
        if self.algorithm_id == "band_ratio":
            bands = (
                self.numerator_low_hz, self.numerator_high_hz,
                self.denominator_low_hz, self.denominator_high_hz,
            )
            if any(value is None for value in bands):
                raise ValueError("band_ratio requires numerator and denominator bands")
            assert self.numerator_low_hz is not None and self.numerator_high_hz is not None
            assert self.denominator_low_hz is not None and self.denominator_high_hz is not None
            if self.numerator_high_hz <= self.numerator_low_hz:
                raise ValueError("numerator band must satisfy high_hz > low_hz")
            if self.denominator_high_hz <= self.denominator_low_hz:
                raise ValueError("denominator band must satisfy high_hz > low_hz")
        if self.mode == "dynamic" and self.time.end_s - self.time.start_s < 4.0:
            raise ValueError("dynamic official analysis requires at least 4 seconds")
        return self

    def runtime_config(self) -> dict[str, Any]:
        config: dict[str, Any] = {
            "channel": str(self.channel or (self.channels or [""])[0]), "mode": self.mode,
            "start_s": float(self.time.start_s), "end_s": float(self.time.end_s),
            "window_s": float(self.dynamic_window_s), "step_s": float(self.refresh_step_s),
        }
        if self.algorithm_id in {"rbp", "cortical_hai", "meditation_feedback", "fatigue_index", "brainbeat_individualized"} and self.channels:
            config["channels"] = list(self.channels)
        if self.algorithm_id == "psd":
            config["channels"] = list(self.channels or [])
            config.pop("channel", None)
        if self.algorithm_id == "faa":
            config["f4_channel"] = str(self.f4_channel)
            config["discard_s"] = self.discard_s
        if self.algorithm_id == "brainbeat":
            config["secondary_channel"] = str(self.secondary_channel)
        if self.algorithm_id == "theta_beta":
            config["frequency_mode"] = self.frequency_mode
        if self.algorithm_id in {"peak_frequency", "psd", "stft", "faa"}:
            config.update({"low_hz": float(self.low_hz), "high_hz": float(self.high_hz)})
        config["notch_hz"] = None if self.notch_hz is None else float(self.notch_hz)
        if self.algorithm_id == "band_ratio":
            config.update({
                "numerator_low_hz": float(self.numerator_low_hz),
                "numerator_high_hz": float(self.numerator_high_hz),
                "denominator_low_hz": float(self.denominator_low_hz),
                "denominator_high_hz": float(self.denominator_high_hz),
            })
        return config

    def montage_snapshot(self) -> dict[str, Any] | None:
        if not self.analysis_montage_id:
            return None
        return {
            "id": self.analysis_montage_id,
            "revision": self.analysis_montage_revision,
            "fingerprint": self.analysis_montage_fingerprint,
            "outputs": self.analysis_montage_outputs or [],
        }
