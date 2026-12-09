"""Brainbeat-owned construction of its ordered Fz/Pz spectral input."""

from __future__ import annotations

from app.algorithm_runtime.contracts import AlgorithmInputs
from app.algorithm_runtime.signal_source import SpectralSourceRequest
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.contracts.types import SampleRange


def load_brainbeat_spectrum(
    inputs: AlgorithmInputs,
    *,
    fz_channel: str,
    pz_channel: str,
    start_s: float,
    end_s: float,
    notch_hz: float | None,
):
    """Load one paired Welch estimate without hiding role or sample order."""
    if not hasattr(inputs.payload, "load_spectral_source"):
        raise TypeError("Brainbeat requires the typed spectral source boundary")
    sfreq = inputs.sfreq_hz
    sample_range = SampleRange.from_seconds(start_s, end_s, sfreq)
    start_sample = sample_range.start_sample
    end_sample = min(int(round(inputs.duration_s * sfreq)), sample_range.end_sample)
    montage_id, montage_fingerprint = inputs.payload.signal_source_identity()
    filter_low_hz, filter_high_hz = ANALYSIS_CONTRACT["bandpass_hz"]
    request = SpectralSourceRequest(
        roles=("Fz", "Pz"),
        start_sample=start_sample,
        end_sample=end_sample,
        expected_sfreq_hz=sfreq,
        montage_id=montage_id,
        montage_fingerprint=montage_fingerprint,
        filter_low_hz=filter_low_hz,
        filter_high_hz=filter_high_hz,
        output_low_hz=1.0,
        output_high_hz=30.0,
        notch_hz=notch_hz,
    )
    return inputs.payload.load_spectral_source(
        request,
        role_to_channel={"Fz": fz_channel, "Pz": pz_channel},
    )
