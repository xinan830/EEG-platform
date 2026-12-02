from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path

import numpy as np
import pytest
from scipy import signal

MANIFEST_PATH = Path(__file__).parent / "fixtures" / "eeg_process_reference_manifest.json"

def _fixture(manifest: dict) -> tuple[np.ndarray, np.ndarray, list[str]]:
    fixture = manifest["fixture"]
    sfreq = float(fixture["sampling_rate_hz"])
    time_s = np.arange(fixture["sample_count"], dtype=np.float64) / sfreq
    formulas = {
        "Fz": 20e-6 * np.sin(2 * np.pi * 6 * time_s) + 10e-6 * np.sin(2 * np.pi * 20 * time_s),
        "Pz": 20e-6 * np.sin(2 * np.pi * 10 * time_s) + 5e-6 * np.sin(2 * np.pi * 6 * time_s),
        "Oz": 15e-6 * np.sin(2 * np.pi * 10 * time_s) + 8e-6 * np.sin(2 * np.pi * 2 * time_s),
        "F3": 10e-6 * np.sin(2 * np.pi * 10 * time_s),
        "F4": 20e-6 * np.sin(2 * np.pi * 10 * time_s),
    }
    channels = fixture["channel_order"]
    return time_s, np.column_stack([formulas[name] for name in channels]), channels


def _faa_f4_double_amplitude(values_v: np.ndarray, sfreq: float) -> float:
    samples_per_epoch = int(2 * sfreq)
    window = signal.get_window("hann", samples_per_epoch)
    scale = 1.0 / (sfreq * np.sum(window**2))
    epoch_psds = []
    for start in range(0, len(values_v) - samples_per_epoch + 1, samples_per_epoch // 2):
        epoch = values_v[start:start + samples_per_epoch]
        epoch = epoch - np.mean(epoch, axis=0, keepdims=True)
        if np.max(np.abs(epoch)) <= 150e-6:
            spectrum = np.fft.rfft(epoch * window[:, None], axis=0)
            psd = np.abs(spectrum) ** 2 * scale
            psd[1:-1] *= 2
            epoch_psds.append(psd.T)
    freqs = np.fft.rfftfreq(samples_per_epoch, d=1 / sfreq)
    mean_psd = np.mean(epoch_psds, axis=0)
    alpha = (freqs >= 8) & (freqs <= 13)
    f3, f4 = (np.trapezoid(mean_psd[channel, alpha], freqs[alpha]) for channel in (0, 1))
    return float(np.log(f4) - np.log(f3))


def test_reference_fixture_pins_sources_environment_units_and_signal_identity():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    fixture = manifest["fixture"]
    formulas = json.dumps(fixture["channel_formulas"], sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(formulas.encode()).hexdigest() == fixture["formula_sha256"]
    assert all(len(value) == 64 for value in manifest["source_identity"]["source_sha256"].values())
    assert manifest["reference_environment"] == {
        "platform": "Windows x64", "python": "3.10.20", "numpy": "2.2.6",
        "scipy": "1.15.3", "mne": "1.12.1", "specparam": "2.0.0rc6",
    }
    assert fixture["sample_layout"] == "samples_by_channels"
    assert fixture["dtype"] == "float64"
    assert fixture["unit"] == "V"
    assert fixture["channel_order"] == ["Fz", "Pz", "Oz", "F3", "F4"]

    _, samples_v, channels = _fixture(manifest)
    assert samples_v.shape == (fixture["sample_count"], len(fixture["channel_order"]))
    assert samples_v.dtype == np.float64
    assert channels == fixture["channel_order"]
    assert hashlib.sha256(samples_v.astype("<f8", copy=False).tobytes()).hexdigest() == fixture["samples_sha256_le_f64"]


def test_frozen_reference_outputs_match_formula_and_locked_runtime():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    _, samples_v, _ = _fixture(manifest)
    sfreq = float(manifest["fixture"]["sampling_rate_hz"])
    expected = manifest["frozen_reference_outputs"]["faa_f4_double_amplitude_value"]
    assert _faa_f4_double_amplitude(samples_v[:, [3, 4]], sfreq) == pytest.approx(
        expected, rel=1e-10, abs=1e-12
    )

    expected_env = manifest["reference_environment"]
    actual = {
        "numpy": np.__version__,
        "scipy": importlib.metadata.version("scipy"),
    }
    if any(actual[key] != expected_env[key] for key in actual):
        pytest.skip("Welch digest requires the pinned reference NumPy/SciPy versions")
    freqs, psd = signal.welch(
        samples_v[:, 0], fs=sfreq, window="hann", nperseg=int(2 * sfreq),
        noverlap=int(sfreq), nfft=int(2 * sfreq), detrend="constant",
        scaling="density", average="mean",
    )
    payload = np.concatenate((freqs.astype("<f8"), psd.astype("<f8").ravel())).tobytes()
    digest = manifest["frozen_reference_outputs"]["welch_2s_fz_frequency_psd_sha256_le_f64"]
    assert hashlib.sha256(payload).hexdigest() == digest


def test_frozen_rbp_denominators_deliberately_differ():
    from types import SimpleNamespace
    from app.algorithms.rbp.official import five_band_shares
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    baseline = manifest["frozen_reference_outputs"]["rbp_constant_density"]
    frequencies = np.arange(1., 50.25, .25)
    density = np.full((1, len(frequencies)), 1e-12)
    _, platform = five_band_shares(SimpleNamespace(freqs=frequencies, psd=density))
    reference = {name: (high - low) / 29 for name, low, high in
                 [("delta", 1, 4), ("theta", 4, 8), ("alpha", 8, 13), ("beta", 13, 30)]}
    assert platform == pytest.approx(baseline["platform_five_band_shares"], rel=1e-10)
    assert reference == pytest.approx(baseline["reference_four_band_shares"], rel=1e-10)
    assert platform["alpha"] != reference["alpha"]
