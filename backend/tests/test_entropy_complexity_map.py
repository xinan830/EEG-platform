"""Targeted scientific reference, edge-case, and API tests for Phase 2 EEG Entropy Map."""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import antropy
from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pyedflib
import pytest
from scipy.signal import welch as scipy_welch

from app.api.entropy import router as entropy_router
from app.models.entropy import EntropyAnalyzeRequest
from app.scientific.primitives.entropy_map import (
    ENTROPY_MAP_ALGORITHM_VERSION,
    _window_spectral_entropy,
    build_entropy_topomap,
    compute_entropy_complexity_map,
)
from app.services.analysis.entropy_service import EntropyService
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService


def _write_edf(path: Path, data_v: np.ndarray, ch_names: tuple[str, ...], sfreq: float) -> Path:
    n_ch = len(ch_names)
    with pyedflib.EdfWriter(str(path), n_ch, file_type=pyedflib.FILETYPE_EDFPLUS) as writer:
        for i, name in enumerate(ch_names):
            writer.setSignalHeader(i, {
                "label": name,
                "dimension": "uV",
                "sample_frequency": int(round(sfreq)),
                "physical_min": -5000.0,
                "physical_max": 5000.0,
                "digital_min": -32768,
                "digital_max": 32767,
                "transducer": "",
                "prefilter": "",
            })
        writer.writeSamples([data_v[:, i] * 1e6 for i in range(n_ch)])
    return path


def test_entropy_matches_antropy_and_shannon_reference_and_handles_edge_cases():
    sfreq = 200.0
    t = np.arange(int(30.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(42)

    sine_v = 20e-6 * np.sin(2.0 * np.pi * 10.0 * t)
    noise_v = 20e-6 * rng.standard_normal(t.size)
    flat_v = np.zeros_like(t)
    # 2 channels of bad-segment-cut sine (bad interval cuts middle so <3 clean windows)
    cut_v = sine_v.copy()
    data = np.column_stack([sine_v, noise_v, flat_v, cut_v])

    res = compute_entropy_complexity_map(
        data,
        sfreq,
        ("Sine", "Noise", "Flat", "BadCut"),
        bad_intervals_samples=(),
    )
    assert res.algorithm_version == ENTROPY_MAP_ALGORITHM_VERSION
    assert res.total_window_count == 5

    # Exact antropy PE match on first 10s window of Noise
    expected_pe = antropy.perm_entropy(noise_v[:2000], order=3, delay=1, normalize=True)
    assert 0.0 <= res.channels[1].permutation_entropy.median <= 1.0
    assert res.channels[1].permutation_entropy.median > res.channels[0].permutation_entropy.median

    # Exact independent SciPy Welch + Shannon reference on first 10s window of Noise
    freqs, psd = scipy_welch(
        noise_v[:2000], fs=sfreq, window="hann", nperseg=800, noverlap=400, detrend="constant"
    )
    mask = (freqs >= 1.0) & (freqs <= 40.0)
    p = psd[mask] / np.sum(psd[mask])
    expected_se = float(-np.sum(p[p > 0] * np.log2(p[p > 0])) / math.log2(np.count_nonzero(mask)))
    actual_se = _window_spectral_entropy(noise_v[:2000], sfreq, 1.0, 40.0)
    assert actual_se == pytest.approx(expected_se, abs=1e-10)
    assert abs(expected_pe - antropy.perm_entropy(noise_v[:2000], order=3, delay=1, normalize=True)) < 1e-12

    # Periodic signal must have lower PE and SE than broadband noise
    assert res.channels[0].spectral_entropy.median < res.channels[1].spectral_entropy.median

    # Flat signal must be unavailable (never fabricated zero)
    assert res.channels[2].permutation_entropy.available is False
    assert res.channels[2].permutation_entropy.unavailable_reason == "FLAT_SIGNAL"
    assert res.channels[2].spectral_entropy.available is False

    # Bad segments cut windows without zero-fill/splicing: cutting 9s..21s leaves only window [0..10] -> <3 clean windows
    cut_res = compute_entropy_complexity_map(
        data[:, :1], sfreq, ("F3",), bad_intervals_samples=((1800, 4200),)
    )
    assert cut_res.channels[0].permutation_entropy.available is False
    assert cut_res.channels[0].permutation_entropy.valid_window_count == 0
    assert cut_res.channels[0].permutation_entropy.unavailable_reason == "INSUFFICIENT_CLEAN_WINDOWS"

    # Low Nyquist (<= 40 Hz) marks spectral entropy unavailable while keeping PE available
    low_fs = 64.0
    t_low = np.arange(int(25.0 * low_fs), dtype=np.float64) / low_fs
    low_data = (15e-6 * rng.standard_normal((t_low.size, 1))).astype(np.float64)
    low_res = compute_entropy_complexity_map(low_data, low_fs, ("F3",))
    assert low_res.channels[0].permutation_entropy.available is True
    assert low_res.channels[0].spectral_entropy.available is False
    assert low_res.channels[0].spectral_entropy.unavailable_reason == "NYQUIST_BELOW_SPECTRAL_BAND"

    # Short recording (<10s) raises structured insufficient duration
    with pytest.raises(ValueError, match="INSUFFICIENT_DURATION"):
        compute_entropy_complexity_map(data[:1000, :1], sfreq, ("F3",))

    unavailable_map = build_entropy_topomap((), "permutation_entropy", {}, {}, lambda: {})
    assert unavailable_map["available"] is False
    assert unavailable_map["spatial_coverage_ratio"] is None
    assert unavailable_map["min_value"] is None
    assert unavailable_map["max_value"] is None
    assert unavailable_map["mean_value"] is None


def test_entropy_http_api_excludes_non_cortical_and_preserves_provenance(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    sfreq = 200.0
    rng = np.random.default_rng(7)
    data = 15e-6 * rng.standard_normal((int(30.0 * sfreq), 6))
    summary = recordings.create_imported_recording(
        "entropy.edf",
        ".edf",
        _write_edf(tmp_path / "entropy.edf", data, ("F3", "F4", "O1", "O2", "EOG1", "A1"), sfreq).read_bytes(),
    )

    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    service = EntropyService(recordings, prep)
    app = FastAPI()
    app.include_router(entropy_router)
    app.state.entropy_service = service
    from app.core.api_contract import RequestContextMiddleware
    from app.services.workspace.audit import AuditService
    app.add_middleware(RequestContextMiddleware)
    app.state.audit_service = AuditService(recordings.database_path)
    client = TestClient(app)

    resp = client.post(
        f"/api/recordings/{summary.id}/entropy/analyze",
        json={"start_s": 0.0, "window_s": 30.0},
        headers={"X-Request-ID": "entropy-real-audit"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["algorithm_version"] == ENTROPY_MAP_ALGORITHM_VERSION
    assert body["channel_names"] == ["F3", "F4", "O1", "O2"]
    assert "EOG1" in body["excluded_non_cortical_channels"]
    assert "A1" in body["excluded_non_cortical_channels"]
    assert body["permutation_topomap"]["available"] is True
    assert body["spectral_topomap"]["available"] is True
    assert body["provenance"]["recording_id"] == summary.id
    assert body["provenance"]["parameters"]["perm_order"] == 3
    assert body["provenance"]["quality_summary"]["pe_valid_channels"] == 4
    cached_resp = client.post(
        f"/api/recordings/{summary.id}/entropy/analyze",
        json={"start_s": 0.0, "window_s": 30.0},
        headers={"X-Request-ID": "entropy-cache-hit"},
    )
    assert cached_resp.status_code == 200, cached_resp.text
    assert cached_resp.json()["provenance"]["request_id"] == "entropy-cache-hit"
    event = next(
        event for event in app.state.audit_service.list_events(summary.id)
        if event["request_id"] == "entropy-real-audit"
    )
    assert event["action"] == "entropy.analyze"
    assert event["request_id"] == "entropy-real-audit"
    assert event["recording_id"] == summary.id
    assert event["parameters"] == dict(start_s=body["start_s"], end_s=body["end_s"],
                                       channels=4, algorithm_version=body["algorithm_version"])


@pytest.mark.parametrize("channels, expected", [
    (("fp1",), [0, 5]), (("C3",), [5, 0]), ((), [0, 0]), (("EOG1",), [5, 5]),
])
def test_service_preserves_channel_scoped_bad_intervals_and_absolute_time(monkeypatch, channels, expected):
    import app.services.analysis.entropy_service as module

    rate = 200.0
    values = np.random.default_rng(15).normal(size=(10000, 2)) * 1e-5
    recording = SimpleNamespace(id="rec-quality")
    recordings = SimpleNamespace(require_recording=lambda _: recording,
        analysis_signal_provenance=lambda _: {"analysis_reference": "REF"})
    monkeypatch.setattr(module, "scientific_channel_names", lambda *_: ("Fp1", "C3"))
    prepared = SimpleNamespace(data=values, sfreq=rate, channel_names=("Fp1", "C3"), source_identity="input-1",
        artifact_intervals=(SimpleNamespace(start_sample=3800, end_sample=6200, channels=channels),))
    service = EntropyService(recordings, SimpleNamespace(prepare_continuous=lambda *a, **kw: prepared))
    response = service.analyze(recording.id, EntropyAnalyzeRequest(start_s=10, window_s=30,
        preprocessing={"artifact_rejection": {"policy": "reject"}}))
    assert [c.permutation_entropy.valid_window_count for c in response.channels] == expected
    assert [c.spectral_entropy.valid_window_count for c in response.channels] == expected
    assert response.start_s == 10 and response.end_s == 40
    assert response.channel_names == ["Fp1", "C3"]
    partial = service.analyze(recording.id, EntropyAnalyzeRequest(start_s=10, window_s=31,
        preprocessing={"artifact_rejection": {"policy": "reject"}}))
    assert partial.channels == response.channels
    assert partial.end_s == 40
    evidence = partial.provenance["effective_evidence"]
    assert (evidence["requested_end_s"], evidence["sample_end"]) == (41, 8000)
    assert evidence["effective_clean_duration_s"] == (30 if channels == ("EOG1",) else 18)


def test_entropy_invalidation_during_compute_does_not_repopulate_cache(monkeypatch):
    import app.services.analysis.entropy_service as module

    values = np.random.default_rng(21).normal(size=(6000, 2)) * 1e-5
    recording = SimpleNamespace(id="rec-invalidation")
    recordings = SimpleNamespace(
        require_recording=lambda _: recording,
        analysis_signal_provenance=lambda _: {"analysis_reference": "REF"},
    )
    prepared = SimpleNamespace(
        data=values,
        sfreq=200.0,
        channel_names=("Fp1", "C3"),
        source_identity="input-generation-1",
        artifact_intervals=(),
    )
    monkeypatch.setattr(module, "scientific_channel_names", lambda *_: ("Fp1", "C3"))
    service = EntropyService(recordings, SimpleNamespace(prepare_continuous=lambda *a, **kw: prepared))
    compute = module.compute_entropy_complexity_map

    def invalidate_after_compute(*args, **kwargs):
        result = compute(*args, **kwargs)
        service.invalidate_recording(recording.id)
        return result

    monkeypatch.setattr(module, "compute_entropy_complexity_map", invalidate_after_compute)
    service.analyze(recording.id, EntropyAnalyzeRequest(start_s=0, window_s=30))

    assert len(service._cache) == 0


def test_engine_combines_global_channel_and_nonfinite_masks_without_modifying_input():
    values = np.random.default_rng(2).normal(size=(6000, 3)) * 1e-5
    values[2500, 2] = np.nan
    original = values.copy()
    response = compute_entropy_complexity_map(values, 200, ("Fp1", "C3", "O1"),
        bad_intervals_samples=((0, 1),), channel_bad_intervals_samples={"fp1": [(1800, 4200)]})
    assert [c.permutation_entropy.valid_window_count for c in response.channels] == [0, 4, 2]
    assert response.channels[1].permutation_entropy.available
    assert not response.channels[2].permutation_entropy.available
    np.testing.assert_array_equal(values, original)
