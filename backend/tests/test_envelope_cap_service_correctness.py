"""CAP service regressions for recorded coordinates and cancellation before publication."""

from concurrent.futures import CancelledError
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

import app.scientific.primitives.envelope_cap_clustering as clustering
import app.services.analysis.envelope_preparation as service_module
from app.models.envelope_cap import EnvelopeCapAnalyzeRequest, EnvelopeCapAnalyzeResponse
from app.models.recording import RecordingSummary
from app.services.analysis.envelope_cap_service import EnvelopeCapService
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.services.recordings.electrode_locations import recording_map_coordinates


@pytest.fixture
def cap_fixture(monkeypatch):
    channels = ("F3", "F4", "O1", "O2")
    recording = RecordingSummary("cap-probe", "cap.edf", "cap.edf", ".edf", "2026-12-14",
        sfreq=200.0, duration_s=8.0, channels=channels, source_sha256="fixture-sha")
    geometry = {
        "schema_version": "recording-electrode-geometry-v1",
        "coordinate_unit": "m", "coordinate_frame": "head",
        "source_id": "CAP-custom-array", "source_kind": "source_provided",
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
    time_s = np.arange(1600) / 200.0
    data = np.column_stack([(10 + i + 3 * np.sin(2 * np.pi * (.2 + i * .03) * time_s))
        * 1e-6 * np.sin(2 * np.pi * 10 * time_s) for i in range(4)])
    coordinator = ScientificComputeCoordinator(max_active=1)

    def prepare(*args, **kwargs):
        assert coordinator.snapshot()["active"] == 1
        assert kwargs["execution_context"] is not None
        return SimpleNamespace(data=data, sfreq=200.0, channel_names=channels, source_identity="CAP-fixture")

    prep = SimpleNamespace(prepare_continuous=prepare)
    monkeypatch.setattr(service_module, "scientific_channel_names", lambda *args: channels)
    service = EnvelopeCapService(recordings, prep, compute_coordinator=coordinator)
    return service, coordinator, provenance, recording


@pytest.mark.parametrize("missing_site", [False, True])
def test_recorded_coordinates_override_standard_lookup_without_filling_missing_sites(monkeypatch, cap_fixture, missing_site):
    service, coordinator, provenance, recording = cap_fixture
    assert not hasattr(recording, "electrode_geometry")
    if missing_site:
        provenance["electrode_geometry"]["electrodes"].pop()

    def forbid_standard_lookup(*args):
        pytest.fail("recorded geometry must not be mixed with standard-template coordinates")

    monkeypatch.setattr(service_module, "resolve_montage_2d_coordinates", forbid_standard_lookup)
    response = service.analyze(recording.id, EnvelopeCapAnalyzeRequest(state_count=2), request_id="custom-map")
    assert response.provenance["topomap_coordinate_source"] == "recording_geometry"
    assert response.provenance["electrode_geometry"] == provenance["electrode_geometry"]
    if missing_site:
        assert not response.topomap_available
        assert all(not state.topomap.available for state in response.states)
    else:
        assert response.topomap_available
        expected = recording_map_coordinates(provenance["electrode_geometry"], list(recording.channels))
        for point in response.states[0].topomap.points:
            assert (point.x, point.y) == expected[point.channel.casefold()]
        provenance["electrode_geometry"]["electrodes"][0]["position_m"][0] -= .005
        refreshed = service.analyze(recording.id, EnvelopeCapAnalyzeRequest(state_count=2))
        updated = recording_map_coordinates(provenance["electrode_geometry"], list(recording.channels))
        assert updated["f3"] != expected["f3"]
        point = next(p for p in refreshed.states[0].topomap.points if p.channel == "F3")
        assert (point.x, point.y) == updated["f3"]
    snapshot = coordinator.snapshot()
    assert snapshot["active"] == 0
    # Preparation, filtering, Hilbert, and clustering have distinct admissions.
    assert snapshot["metrics"]["acquired"]["batch"] >= 10


@pytest.mark.parametrize("cancel_at", ["stability", "cache_copy"])
def test_service_cancellation_never_publishes_results_or_leaks_admission(monkeypatch, cap_fixture, cancel_at):
    service, coordinator, _, recording = cap_fixture
    cancelled = Event()
    observed = []
    original_fit = clustering._fit_kmeans
    original_copy = EnvelopeCapAnalyzeResponse.model_copy

    def check_cancelled():
        if cancelled.is_set():
            raise CancelledError("CAP service cancellation")

    def fit(data, k, seed):
        observed.append(seed)
        result = original_fit(data, k, seed)
        if cancel_at == "stability" and seed == 143:
            cancelled.set()
        return result

    def copy(response, *args, **kwargs):
        result = original_copy(response, *args, **kwargs)
        if cancel_at == "cache_copy":
            cancelled.set()
        return result

    monkeypatch.setattr(clustering, "_fit_kmeans", fit)
    monkeypatch.setattr(EnvelopeCapAnalyzeResponse, "model_copy", copy)
    with pytest.raises(CancelledError):
        service.analyze(recording.id, EnvelopeCapAnalyzeRequest(state_count=2), check_cancelled=check_cancelled)
    if cancel_at == "stability":
        assert observed[-1] == 143
    assert not service._cache
    assert coordinator.snapshot()["active"] == 0
