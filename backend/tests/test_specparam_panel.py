"""Strict Round-2 scientific regression and HTTP contract tests for FOOOF / specparam."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyedflib
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.specparam import router as specparam_router
from app.scientific.primitives.specparam_decompose import (
    SpecparamUnavailableError,
    compute_specparam_decomposition,
)
from app.services.analysis.specparam_service import SpecparamService
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService


def _synthesize_aperiodic_plus_oscillations(
    *,
    sfreq: float = 200.0,
    duration_s: float = 30.0,
    n_channels: int = 4,
    exponent_target: float = 1.4,
    include_peaks: bool = True,
    seed: int = 13,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n_samples = int(round(duration_s * sfreq))
    freqs = np.fft.rfftfreq(n_samples, d=1.0 / sfreq)
    out = np.zeros((n_samples, n_channels), dtype=np.float64)
    t = np.arange(n_samples, dtype=np.float64) / sfreq
    power_exp = -0.5 * exponent_target
    for ch in range(n_channels):
        white = rng.standard_normal(n_samples)
        spec = np.fft.rfft(white)
        scale = np.zeros_like(freqs)
        pos = freqs > 0.5
        scale[pos] = freqs[pos] ** power_exp
        pink = np.fft.irfft(spec * scale, n=n_samples)
        pink = (pink / np.std(pink)) * 12e-6
        if include_peaks:
            alpha = 8e-6 * np.sin(2.0 * np.pi * 10.0 * t + ch * 0.4)
            beta = 4e-6 * np.sin(2.0 * np.pi * 20.0 * t + ch * 0.2)
            out[:, ch] = pink + alpha + beta
        else:
            out[:, ch] = pink
    return out


def _write_edf(path: Path, data_v: np.ndarray, channel_names: tuple[str, ...], sfreq: float) -> bytes:
    data_uv = data_v * 1e6
    with pyedflib.EdfWriter(str(path), len(channel_names), file_type=pyedflib.FILETYPE_EDFPLUS) as writer:
        headers = []
        for idx, ch in enumerate(channel_names):
            col = data_uv[:, idx]
            pmax = max(500.0, float(np.ceil(np.max(np.abs(col)) * 1.25)))
            headers.append({
                "label": ch,
                "dimension": "uV",
                "sample_frequency": sfreq,
                "physical_max": pmax,
                "physical_min": -pmax,
                "digital_max": 32767,
                "digital_min": -32768,
            })
        writer.setSignalHeaders(headers)
        writer.writeSamples([np.ascontiguousarray(data_uv[:, i], dtype=np.float64) for i in range(len(channel_names))])
    return path.read_bytes()


def test_fixed_decomposition_three_tier_quality_and_reliable_peaks():
    data_v = _synthesize_aperiodic_plus_oscillations(exponent_target=1.4, include_peaks=True)
    res = compute_specparam_decomposition(
        data_v, 200.0, ("F3", "F4", "O1", "O2"),
        freq_min_hz=2.0, freq_max_hz=40.0, aperiodic_mode="fixed",
        notch_hz=50.0, filter_low_hz=1.0, filter_high_hz=50.0,
    )
    ch0 = res.channels[0]
    assert ch0.success
    assert ch0.signal_quality == "valid"
    assert ch0.aperiodic_quality == "valid"
    assert ch0.quality_status == "valid"
    assert ch0.exponent is not None and abs(ch0.exponent - 1.4) < 0.25
    assert ch0.reliable_peak_count == 2
    assert all(pk.quality_status == "reliable" for pk in ch0.peaks)
    assert all(pk.snr is not None and pk.snr >= 3.5 for pk in ch0.peaks)
    assert all(pk.subwindow_stability is not None and pk.subwindow_stability >= 0.35 for pk in ch0.peaks)


def test_pure_noise_reliable_peaks_near_zero_across_seeds():
    reliable_counts: list[int] = []
    for seed in (1234, 24, 106):
        noise_v = _synthesize_aperiodic_plus_oscillations(
            n_channels=8, exponent_target=1.4, include_peaks=False, seed=seed
        )
        res = compute_specparam_decomposition(
            noise_v, 200.0, ("F3", "F4", "C3", "C4", "P3", "P4", "O1", "O2"),
            freq_min_hz=2.0, freq_max_hz=40.0,
        )
        reliable_counts.extend(ch.reliable_peak_count for ch in res.channels)
    assert float(np.mean(reliable_counts)) < 0.25


def test_flat_channel_is_marked_invalid():
    data_v = _synthesize_aperiodic_plus_oscillations(n_channels=4)
    data_v[:, 2] = 0.0
    res = compute_specparam_decomposition(data_v, 200.0, ("F3", "F4", "Cz", "O2"))
    cz = res.channels[2]
    assert cz.success is False
    assert cz.quality_status == "invalid"
    assert cz.signal_quality == "invalid"
    assert cz.aperiodic_quality == "invalid"


def test_filter_fit_band_incompatibility_is_rejected():
    data_v = _synthesize_aperiodic_plus_oscillations()
    with pytest.raises(SpecparamUnavailableError) as exc_low:
        compute_specparam_decomposition(
            data_v, 200.0, ("F3", "F4", "O1", "O2"),
            freq_min_hz=2.0, freq_max_hz=40.0, filter_low_hz=8.0, filter_high_hz=50.0,
        )
    assert exc_low.value.code == "FILTER_FIT_BAND_INCOMPATIBLE"


def test_http_round2_gates_aux_channels_bad_segment_scope_and_topomap_hull(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    data_v = _synthesize_aperiodic_plus_oscillations(duration_s=24.0, n_channels=4)
    edf_data = np.column_stack([data_v, np.zeros(data_v.shape[0], dtype=np.float64)])

    summary = recordings.create_imported_recording(
        "sp_test.edf", ".edf", _write_edf(tmp_path / "sp_test.edf", edf_data, ("F3", "F4", "O1", "O2", "A1"), 200.0)
    )
    aux_summary = recordings.create_imported_recording(
        "aux_only.edf", ".edf", _write_edf(tmp_path / "aux_only.edf", data_v, ("EOG1", "EOG2", "ECG1", "EMG1"), 200.0)
    )
    frontal_summary = recordings.create_imported_recording(
        "frontal.edf", ".edf", _write_edf(tmp_path / "frontal.edf", data_v, ("Fp1", "Fp2", "F3", "F4"), 200.0)
    )
    left_summary = recordings.create_imported_recording(
        "left.edf", ".edf", _write_edf(tmp_path / "left.edf", data_v, ("T7", "F7", "P7", "O1"), 200.0)
    )

    prep_service = OfflineScientificPreprocessingService.for_recordings(recordings)
    service = SpecparamService(recordings, prep_service)

    app = FastAPI()
    app.include_router(specparam_router)
    app.state.specparam_service = service
    app.state.recording_service = recordings
    app.state.offline_scientific_preprocessing_service = prep_service
    app.state.audit_service = SimpleNamespace(record=lambda *args, **kwargs: None)
    client = TestClient(app)

    base = client.post(
        f"/api/recordings/{summary.id}/specparam/analyze",
        json={"start_s": 0.0, "window_s": 24.0, "freq_min_hz": 2.0, "freq_max_hz": 40.0},
    )
    assert base.status_code == 200
    base_body = base.json()
    assert base_body["exponent_topomap"]["available"] is True
    assert base_body["channels"][0]["aperiodic_quality"] == "valid"

    # Bad segment scoped ONLY to excluded channel A1 must NOT discard EEG Welch segments
    a1_reject = client.post(
        f"/api/recordings/{summary.id}/specparam/analyze",
        json={
            "start_s": 0.0, "window_s": 24.0, "freq_min_hz": 2.0, "freq_max_hz": 40.0,
            "preprocessing": {
                "artifact_rejection": {
                    "policy": "reject",
                    "peak_to_peak_uv": None,
                    "muscle_zscore_threshold": None,
                    "manual_segments": [{"start_sample": 800, "end_sample": 2000, "channels": ["A1"]}],
                }
            },
        },
    )
    assert a1_reject.status_code == 200
    assert a1_reject.json()["clean_segment_count"] == base_body["clean_segment_count"]

    # Bad segment scoped to F3 MUST discard affected EEG Welch segments
    f3_reject = client.post(
        f"/api/recordings/{summary.id}/specparam/analyze",
        json={
            "start_s": 0.0, "window_s": 24.0, "freq_min_hz": 2.0, "freq_max_hz": 40.0,
            "preprocessing": {
                "artifact_rejection": {
                    "policy": "reject",
                    "peak_to_peak_uv": None,
                    "muscle_zscore_threshold": None,
                    "manual_segments": [{"start_sample": 800, "end_sample": 2000, "channels": ["F3"]}],
                }
            },
        },
    )
    assert f3_reject.status_code == 200
    assert f3_reject.json()["clean_segment_count"] < base_body["clean_segment_count"]

    # Pure EOG1/EOG2/ECG1/EMG1 -> 409 INSUFFICIENT_CORTICAL_CHANNELS
    aux_resp = client.post(f"/api/recordings/{aux_summary.id}/specparam/analyze", json={"window_s": 24.0})
    assert aux_resp.status_code == 409

    # Frontal-only (Fp1,Fp2,F3,F4) & left-only (T7,F7,P7,O1) -> topomap MUST be disabled
    for rec in (frontal_summary, left_summary):
        resp = client.post(f"/api/recordings/{rec.id}/specparam/analyze", json={"window_s": 24.0})
        assert resp.status_code == 200
        assert resp.json()["exponent_topomap"]["available"] is False
        assert resp.json()["exponent_topomap"]["unavailable_reason"]

    # 10s short window -> topomap disabled due to short_window signal_quality
    short_resp = client.post(f"/api/recordings/{summary.id}/specparam/analyze", json={"window_s": 10.0})
    assert short_resp.status_code == 200
    assert short_resp.json()["channels"][0]["signal_quality"] == "low_confidence"
    assert short_resp.json()["exponent_topomap"]["available"] is False
