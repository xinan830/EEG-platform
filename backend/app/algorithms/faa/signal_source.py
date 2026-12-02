"""FAA-owned construction of paired bounded input requests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import numpy as np

from app.algorithm_runtime.contracts import AlgorithmInputs

from .config import FaaConfig


@dataclass(frozen=True)
class FaaSource:
    values_v: np.ndarray
    sfreq_hz: float
    start_sample: int
    end_sample: int
    provenance: dict[str, Any]


def load_faa_source(inputs: AlgorithmInputs, config: FaaConfig, start_s: float, end_s: float) -> FaaSource:
    """Resolve formulas before shared filtering, then discard from the prepared range."""
    source = inputs.payload.load_electrode_signals(
        roles=("F3", "F4"), channels=[inputs.channel, config.f4_channel],
        start_s=start_s, window_s=end_s - start_s, notch_hz=config.notch_hz,
    )
    first = min(len(source.values_v), int(round(config.discard_s * source.sfreq_hz)))
    if first >= len(source.values_v):
        raise ValueError("FAA_RANGE_EMPTY: sample rounding and discard leave no samples")
    channels = source.plan.channels
    if tuple(name.casefold() for name in channels) != (inputs.channel.casefold(), config.f4_channel.casefold()):
        raise ValueError("FAA_ROLES_INVALID: configured left/right sources must resolve to F3/F4 respectively")
    pair = source.values_v[first:, [source.channel_names.index(name) for name in channels]]
    evidence = {
        "sfreq_hz": source.sfreq_hz, "channels": list(channels), "scientific_pipeline": source.evidence,
        "preprocessing_scope": "whole_recording_before_window_slice",
        "preprocessing_range_s": {"start_s": 0., "end_s": inputs.duration_s},
        "requested_range_s": {"start_s": start_s, "end_s": end_s},
        "time_scope": "exact_requested_absolute_range",
        "actual_range_s": {"start_s": (source.start_sample + first) / source.sfreq_hz,
                           "end_s": source.end_sample / source.sfreq_hz},
        "discard_s": config.discard_s, "discard_samples": first,
        "duration_s": (source.end_sample - source.start_sample) / source.sfreq_hz,
        "analyzed_s": len(pair) / source.sfreq_hz,
        "faa_contract": {"method": "paired_epoch_rfft_density", "epoch_s": 2., "overlap_fraction": .5,
                         "step_s": 1., "window": "hann", "detrend": "per_epoch_mean_removal",
                         "software_bandpass": [1., 50.], "notch_hz": config.notch_hz,
                         "minimum_clean_epochs": 10, "artifact_peak_uv": 150.,
                         "alpha_band_hz": [8., 13.], "frequency_resolution_hz": .5},
    }
    return FaaSource(pair, source.sfreq_hz, source.start_sample + first, source.end_sample, evidence)
