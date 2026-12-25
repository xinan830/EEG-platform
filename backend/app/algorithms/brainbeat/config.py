from pydantic import Field, model_validator

from app.algorithm_runtime.contracts import AlgorithmConfigBase


FZ_SOURCE_CHANNELS = frozenset({"fz", "fz-ref", "fz-avg"})
PZ_SOURCE_CHANNELS = frozenset({"pz", "pz-ref", "pz-avg"})


class BrainbeatConfig(AlgorithmConfigBase):
    """Explicit Fz/Pz source channels for independent-window Brainbeat."""

    pz_channel: str = Field(min_length=1, validation_alias="secondary_channel")

    @model_validator(mode="after")
    def validate_pair(self) -> "BrainbeatConfig":
        if self.channel.casefold() == self.pz_channel.casefold():
            raise ValueError("Brainbeat Fz and Pz source channels must be different")
        # This checks syntax only. A named negative requires montage proof in resolve_inputs.
        fz, pz = self.channel.casefold(), self.pz_channel.casefold()
        if (fz, pz) == ("fz", "pz"):
            return self
        if (not fz.startswith("fz-") or not pz.startswith("pz-") or fz[3:] != pz[3:]
                or fz[3:] in {"", "fz", "pz"}):
            raise ValueError("Brainbeat requires Fz as the primary channel and Pz as the secondary channel")
        return self
