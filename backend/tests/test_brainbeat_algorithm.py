from __future__ import annotations

import numpy as np
import pytest
from pydantic import ValidationError

from app.algorithms.brainbeat.runner import BrainbeatAlgorithm
from app.algorithms.brainbeat.individualized_runner import IndividualizedBrainbeatAlgorithm
from app.algorithm_runtime.contracts import AlgorithmInputs
from app.models.official_algorithm_run import OfficialAlgorithmRunConfig
from app.scientific.primitives import SpectralEstimate
from app.scientific.primitives.spectral import band_power
from app.algorithms.brainbeat.official import classic_brainbeat, segment_brainbeat


class FakeRecording:
    id = "brainbeat-test"
    channel_names = ["FZ", "PZ", "O1"]
    sfreq_hz = 200.0
    duration_s = 22.0

    def __init__(self, *, gate_failed: str | None = None):
        self.calls: list[dict[str, object]] = []
        self.requests = []
        self.gate_failed = gate_failed

    def signal_source_identity(self):
        return "raw-recording:brainbeat-test", "source"

    def load_spectral_source(self, request, *, role_to_channel):
        self.requests.append((request, dict(role_to_channel)))
        return self.load_spectrum(
            start_s=request.start_sample / request.expected_sfreq_hz,
            window_s=(request.end_sample - request.start_sample) / request.expected_sfreq_hz,
            channels=[role_to_channel[role] for role in request.roles],
        )

    def load_spectrum(self, *, start_s: float, window_s: float, channels: list[str]):
        self.calls.append({"start_s": start_s, "window_s": window_s, "channels": channels})
        frequencies = np.arange(1.0, 30.25, 0.25)
        fz = np.ones_like(frequencies)
        pz = np.ones_like(frequencies)
        fz[(frequencies >= 4.0) & (frequencies <= 8.0)] = 3.0
        pz[(frequencies >= 8.0) & (frequencies <= 12.0)] = 2.0
        return SpectralEstimate(
            frequencies,
            np.vstack([fz, pz]) * 1e-12,
            1.0 if self.gate_failed is None else 0.5,
            4 if self.gate_failed is None else 2,
            4,
            self.gate_failed,
            ("amplitude_threshold",) if self.gate_failed else (),
            evidence={"fixture": True},
        )


def _config(**overrides):
    values = {
        "channel": "Fz", "secondary_channel": "Pz", "mode": "static",
        "start_s": 0.0, "end_s": 10.0, "window_s": 20.0, "step_s": 1.0,
    }
    values.update(overrides)
    return BrainbeatAlgorithm.config_model.model_validate(values)


def test_static_brainbeat_uses_explicit_fz_pz_and_preserves_ratio_result():
    recording = FakeRecording()
    algorithm = BrainbeatAlgorithm()
    config = _config(channel="fz", secondary_channel="pz")
    inputs = algorithm.resolve_inputs(recording, config)

    result = algorithm.execute_static(inputs, config)

    assert result.value is not None and result.value > 0
    assert result.channel == "FZ/PZ"
    assert recording.calls == [{"start_s": 0.0, "window_s": 10.0, "channels": ["FZ", "PZ"]}]
    request, role_map = recording.requests[0]
    assert request.roles == ("Fz", "Pz")
    assert role_map == {"Fz": "FZ", "Pz": "PZ"}
    assert (request.start_sample, request.end_sample) == (0, 2000)
    assert result.evidence["extensions"]["brainbeat_evidence"]["formula"] == "absolute_power(Fz, 4-8 Hz) / absolute_power(Pz, 8-12 Hz)"
    assert result.evidence["extensions"]["brainbeat_evidence"]["fz_theta_power_v2"] > 0


def test_brainbeat_rejects_missing_or_identical_source_channels():
    algorithm = BrainbeatAlgorithm()
    with pytest.raises(ValidationError, match="requires Fz"):
        _config(channel="Fp1", secondary_channel="Pz")
    with pytest.raises(ValueError, match="must be different"):
        _config(secondary_channel="Fz")
    recording = FakeRecording()
    recording.channel_names = ["Fz", "O1"]
    with pytest.raises(ValueError, match="does not exist"):
        algorithm.resolve_inputs(recording, _config())


def test_dynamic_brainbeat_waits_for_complete_window_and_keeps_quality_failure_null():
    recording = FakeRecording(gate_failed="low_quality")
    algorithm = BrainbeatAlgorithm()
    config = _config(mode="dynamic", end_s=22.0)
    inputs = algorithm.resolve_inputs(recording, config)

    result = algorithm.execute_dynamic(inputs, config)

    assert len(result.values) == len(result.time_s) == len(result.windows)
    assert len(result.values) == 3
    assert all(value is None for value in result.values)
    assert all(state == "Rejected" for state in result.states)
    assert all(failure is not None and failure.code == "PSD_QUALITY_GATE_FAILED" for failure in result.failures)
    assert [call["start_s"] for call in recording.calls] == [0.0, 1.0, 2.0]
    assert [call["window_s"] for call in recording.calls] == [20.0, 20.0, 20.0]


def test_official_run_boundary_accepts_brainbeat_secondary_channel():
    config = OfficialAlgorithmRunConfig.model_validate({
        "algorithm_id": "brainbeat", "channel": "Fz", "secondary_channel": "Pz",
        "time": {"start_s": 0.0, "end_s": 10.0}, "mode": "static",
    })
    assert config.runtime_config()["secondary_channel"] == "Pz"
    dynamic = OfficialAlgorithmRunConfig.model_validate({
        "algorithm_id": "brainbeat_individualized", "channels": ["Fz", "Pz", "Oz"],
        "time": {"start_s": 0.0, "end_s": 22.0}, "mode": "dynamic",
    })
    assert dynamic.dynamic_window_s == 4
    assert dynamic.runtime_config()["window_s"] == 4
    assert dynamic.runtime_config()["channels"] == ["Fz", "Pz", "Oz"]

    with pytest.raises(ValidationError, match="Fz and Pz"):
        OfficialAlgorithmRunConfig.model_validate({
            "algorithm_id": "brainbeat", "channel": "Fz",
            "time": {"start_s": 0.0, "end_s": 10.0},
        })


def test_brainbeat_uses_shared_boundary_interpolated_band_power():
    frequencies = np.arange(1.0, 30.25, 0.25)
    fz = frequencies ** 2
    pz = frequencies ** 1.5
    iapf = 10.3
    theta = band_power(frequencies, fz, max(4.0, iapf - 6.0), iapf - 2.0)
    alpha = band_power(frequencies, pz, iapf - 2.0, iapf + 2.0)
    expected = (theta / band_power(frequencies, fz, 1.0, 30.0)) / (
        alpha / band_power(frequencies, pz, 1.0, 30.0) + 1e-20
    )

    assert segment_brainbeat(frequencies, fz, pz, iapf) == pytest.approx(expected)


def test_classic_brainbeat_uses_absolute_fixed_band_powers_only():
    frequencies = np.arange(1.0, 30.25, 0.25)
    fz = np.ones_like(frequencies)
    pz = np.ones_like(frequencies)
    fz[(frequencies >= 4.0) & (frequencies <= 8.0)] = 3.0
    pz[(frequencies >= 8.0) & (frequencies <= 12.0)] = 2.0
    expected = band_power(frequencies, fz, 4.0, 8.0) / band_power(frequencies, pz, 8.0, 12.0)

    actual = classic_brainbeat(frequencies, fz, pz)
    fz[frequencies > 12.0] *= 1000.0
    pz[(frequencies < 8.0) | (frequencies > 12.0)] *= 1000.0

    assert actual == pytest.approx(expected)
    assert classic_brainbeat(frequencies, fz, pz) == pytest.approx(expected)


def test_individualized_identity_keeps_iapf_relative_formula():
    assert IndividualizedBrainbeatAlgorithm.manifest.algorithm_id == "brainbeat_individualized"
    assert IndividualizedBrainbeatAlgorithm.manifest.output_contract.dynamic_result_type == "structured_series"
