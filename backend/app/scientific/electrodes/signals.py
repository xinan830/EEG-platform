"""Role-ordered prepared samples plus their independent quality sources (V/float64)."""

from dataclasses import dataclass
from typing import Any

import numpy as np

from .analysis_roles import ElectrodeRolePlan
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT


@dataclass(frozen=True)
class ElectrodeSignalWindow:
    values_v: np.ndarray
    channel_names: tuple[str, ...]
    plan: ElectrodeRolePlan
    sfreq_hz: float
    start_sample: int
    end_sample: int
    evidence: dict[str, Any]

    def __post_init__(self) -> None:
        if (self.values_v.dtype != np.dtype("float64") or self.values_v.ndim != 2
                or self.values_v.shape != (self.end_sample - self.start_sample, len(self.channel_names))
                or not np.isfinite(self.sfreq_hz) or self.sfreq_hz <= 0
                or self.start_sample < 0 or self.end_sample <= self.start_sample):
            raise ValueError("ELECTRODE_SIGNAL_INVALID: expected bounded sample-major float64 volts")
        if len(set(self.channel_names)) != len(self.channel_names) or not set(self.plan.channels) <= set(self.channel_names):
            raise ValueError("ELECTRODE_SIGNAL_INVALID: channels must cover the resolved roles uniquely")

    def role_signal(self, role: str) -> np.ndarray:
        channel = self.plan.channels[self.plan.roles.index(role)]
        return self.values_v[:, self.channel_names.index(channel)]

    def quality_sources(self, role: str) -> np.ndarray:
        channel = self.plan.channels[self.plan.roles.index(role)]
        sources = (channel,)
        if role == "Oz" and self.plan.virtual_oz:
            sources = (channel, self.plan.virtual_oz.o1, self.plan.virtual_oz.o2)
        return self.values_v[:, [self.channel_names.index(name) for name in sources]]


def pipeline_evidence(
    plan: ElectrodeRolePlan, names: tuple[str, ...], *, notch_hz: float | None, scope: str,
) -> dict[str, Any]:
    """Evidence for the one shared filter stage; spectral ranges belong to the module."""
    return {
        "contract_id": "shared-eeg-preprocessing-v1",
        "signal": {"dtype": "float64", "unit": "V", "layout": "samples_by_channels", "channel_order": list(names)},
        "electrode_roles": plan.evidence(), "virtual_oz": plan.evidence()["virtual_oz"],
        "shared_preprocessing": {
            "applied_once": True, "bandpass_hz": list(ANALYSIS_CONTRACT["bandpass_hz"]),
            "filter": "butterworth_order_4_sos", "phase": "zero_phase", "notch_hz": notch_hz,
            "notch_quality_factor": ANALYSIS_CONTRACT["notch_quality_factor"], "scope": scope,
        },
    }
