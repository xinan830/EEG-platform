"""Explicit source snapshot for automatic Fz/Pz/Oz role resolution."""

from pydantic import Field, model_validator

from app.algorithm_runtime.contracts import AlgorithmConfigBase


class CorticalHaiConfig(AlgorithmConfigBase):
    channel: str = "Fz"
    channels: list[str] = Field(min_length=3, max_length=4)

    @model_validator(mode="after")
    def validate_sources(self) -> "CorticalHaiConfig":
        selected = [name.strip() for name in self.channels]
        if any(not name for name in selected) or len({name.casefold() for name in selected}) != len(selected):
            raise ValueError("CORTICAL_HAI_CHANNELS_INVALID: source channels must be nonempty and unique")
        self.channels = selected
        self.channel = selected[0]
        if self.end_s - self.start_s < 4:
            raise ValueError("CORTICAL_HAI_RANGE_INVALID: at least 4 seconds required")
        return self
