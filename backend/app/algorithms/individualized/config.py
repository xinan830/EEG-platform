"""Immutable source snapshot and fixed canonical 4s/1s metric policy."""

from pydantic import ConfigDict, Field, model_validator

from app.algorithm_runtime.contracts import AlgorithmConfigBase


class IndividualizedConfig(AlgorithmConfigBase):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    channel: str = "Fz"
    channels: list[str] = Field(min_length=3, max_length=4)
    window_s: float = 4.
    step_s: float = 1.

    @model_validator(mode="after")
    def sources_and_grid(self):
        names = [name.strip() for name in self.channels]
        if any(not name for name in names) or len(set(name.casefold() for name in names)) != len(names):
            raise ValueError("INDIVIDUALIZED_CHANNELS_INVALID")
        if self.mode == "dynamic" and (self.window_s, self.step_s) != (4., 1.):
            raise ValueError("INDIVIDUALIZED_GRID_INVALID: fixed 4s window and 1s step required")
        if self.end_s - self.start_s < 4:
            raise ValueError("INDIVIDUALIZED_RANGE_INVALID: at least 4s required")
        self.channels, self.channel = names, names[0]
        if self.mode == "static":
            self.window_s, self.step_s = 4., 1.
        return self
