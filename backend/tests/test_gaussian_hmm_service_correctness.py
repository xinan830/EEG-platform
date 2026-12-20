"""HMM service regressions for authoritative geometry and canceled cache work."""

from concurrent.futures import CancelledError
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

import app.scientific.primitives.gaussian_hmm as engine
import app.services.analysis.envelope_preparation as service_module
from app.models.gaussian_hmm import GaussianHmmAnalyzeRequest, GaussianHmmAnalyzeResponse
from app.models.recording import RecordingSummary
from app.services.analysis.gaussian_hmm_service import GaussianHmmService
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.services.recordings.electrode_locations import recording_map_coordinates


@pytest.fixture
def hmm_service(monkeypatch):
    channels = ("F3", "F4", "O1", "O2")
    recording = RecordingSummary("hmm-probe", "hmm.edf", "hmm.edf", ".edf", "2026-12-14",
        sfreq=200., duration_s=40., channels=channels, source_sha256="fixture-sha")
    geometry = {
        "schema_version": "recording-electrode-geometry-v1",
        "coordinate_unit": "m", "coordinate_frame": "head",
        "source_id": "HMM-custom-array", "source_kind": "source_provided",
        "source_sha256": "b" * 64, "coordinate_transform": "synthetic head-frame fixture, m",
        "electrodes": [dict(label=ch, native_channel_index=i, position_m=xyz)
            for i, (ch, xyz) in enumerate(zip(channels, [
                [-.055, .055, .060], [.065, .055, .040],
                [-.055, -.060, .050], [.065, -.065, .040],
            ], strict=True))],
    }
    provenance = {"analysis_reference": "REF", "electrode_geometry": geometry}
    recordings = SimpleNamespace(require_recording=lambda _: recording,
        analysis_signal_provenance=lambda _: provenance)
    times = np.arange(8000) / 200.
    rng = np.random.default_rng(71)
    data = np.column_stack([
        np.where((times < 20) == (i < 2), 22e-6, 4e-6) * np.sin(2 * np.pi * 10 * times)
        + 1e-6 * rng.standard_normal(len(times)) for i in range(4)
    ])
    coordinator = ScientificComputeCoordinator(max_active=1)
    def prepare(*a, **kw):
        assert coordinator.snapshot()["active"] == 1
        assert kw["execution_context"] is not None
        assert kw["preprocessing_spec"].filter_spec.scope == "contiguous_clean_segments"
        return SimpleNamespace(data=data, sfreq=200., channel_names=channels, source_identity="HMM-fixture")
    prep = SimpleNamespace(prepare_continuous=prepare)
    monkeypatch.setattr(service_module, "scientific_channel_names", lambda *a: channels)
    service = GaussianHmmService(recordings, prep, compute_coordinator=coordinator)
    request = GaussianHmmAnalyzeRequest(state_count=2, restart_count=2, compute_candidate_k=False)
    return service, coordinator, provenance, recording, request


@pytest.mark.parametrize("missing", [False, True])
def test_recorded_geometry_is_authoritative_and_part_of_cache_identity(monkeypatch, hmm_service, missing):
    svc, coord, provenance, recording, request = hmm_service
    assert not hasattr(recording, "electrode_geometry")
    if missing:
        provenance["electrode_geometry"]["electrodes"].pop()
    def forbidden(*a):
        pytest.fail("recorded geometry must not be filled with standard-template positions")
    monkeypatch.setattr(service_module, "resolve_montage_2d_coordinates", forbidden)
    response = svc.analyze(recording.id, request)
    assert response.provenance["electrode_geometry"] == provenance["electrode_geometry"]
    assert response.provenance["topomap_coordinate_source"] == "recording_geometry"
    assert response.provenance["topomap_standard_montage"] is None
    assert response.topomap_available == (not missing)
    if not missing:
        expected = recording_map_coordinates(provenance["electrode_geometry"], list(recording.channels))
        for point in response.states[0].topomap.points:
            assert (point.x, point.y) == expected[point.channel.casefold()]
        provenance["electrode_geometry"]["electrodes"][0]["position_m"][0] -= .005
        updated = svc.analyze(recording.id, request)
        assert updated.states[0].topomap.points != response.states[0].topomap.points
        assert len(svc._cache) == 2  # unchanged waveform identity, changed coordinate identity
    snapshot = coord.snapshot()
    assert snapshot["active"] == 0
    assert snapshot["metrics"]["acquired"]["batch"] >= 10


@pytest.mark.parametrize("cancel_at", ["last_fit", "cache_copy", "cache_hit_copy"])
def test_final_fit_and_copy_cancellation_cannot_return_or_publish(monkeypatch, hmm_service, cancel_at):
    svc, coord, _, recording, request = hmm_service
    if cancel_at == "cache_hit_copy":
        svc.analyze(recording.id, request)
    cancelled = Event()
    original_fit = engine._fit_single_hmm
    original_copy = GaussianHmmAnalyzeResponse.model_copy
    def check():
        if cancelled.is_set():
            raise CancelledError()
    def fit(*a, **kw):
        result = original_fit(*a, **kw)
        if cancel_at == "last_fit" and kw["seed"] == 143:
            cancelled.set()
        return result
    def copy(response, *a, **kw):
        result = original_copy(response, *a, **kw)
        if cancel_at in ("cache_copy", "cache_hit_copy"):
            cancelled.set()
        return result
    monkeypatch.setattr(engine, "_fit_single_hmm", fit)
    monkeypatch.setattr(GaussianHmmAnalyzeResponse, "model_copy", copy)
    with pytest.raises(CancelledError):
        svc.analyze(recording.id, request, check_cancelled=check)
    assert len(svc._cache) == (1 if cancel_at == "cache_hit_copy" else 0)
    assert coord.snapshot()["active"] == 0


def test_invalidation_during_snapshot_copy_cannot_republish_old_generation(monkeypatch, hmm_service):
    svc, _, _, recording, request = hmm_service
    original_copy = GaussianHmmAnalyzeResponse.model_copy
    def copy(response, *a, **kw):
        result = original_copy(response, *a, **kw)
        svc.clear_caches()
        return result
    monkeypatch.setattr(GaussianHmmAnalyzeResponse, "model_copy", copy)
    response = svc.analyze(recording.id, request)
    assert response.convergence.converged
    assert not svc._cache
