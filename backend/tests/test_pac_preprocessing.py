"""End-to-end preparation isolation with imported EDF and auxiliary references."""

from concurrent.futures import CancelledError, Future
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.exceptions import RequestValidationError

from app.api.pac import router
from app.core.api_contract import validation_exception_handler
from app.models.pac import PacAnalyzeRequest
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.services.analysis.pac_service import PacService
from app.services.preprocessing.analysis_preprocess_cache import AnalysisPreprocessCache
from app.services.preprocessing.artifact_references import prepare_artifact_references
from app.services.preprocessing.mapped_arrays import MappedArrays
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService
from test_pac_integrity import signal
from test_pac_tort_mi import _write_edf


def imported_fixture(tmp_path):
    recordings = RecordingService(tmp_path / "store", tmp_path / "catalog.sqlite3")
    data = np.column_stack([signal()[:, 0], signal()[:, 0]])
    path = _write_edf(tmp_path / "input.edf", data, ("F3", "F4"), 200)
    recording = recordings.create_imported_recording("input.edf", ".edf", path.read_bytes())
    return recordings, recording, OfflineScientificPreprocessingService.for_recordings(recordings), data


def test_clean_scope_has_own_cache_contract_without_changing_ordinary_preparation(tmp_path):
    recordings, recording, prep, _ = imported_fixture(tmp_path)
    ordinary = prep.prepare_continuous(recording, low_hz=1, high_hz=50, notch_hz=50)
    spec = OfflinePreprocessingSpec(ScientificFilterSpec(1, 50, 50, scope="contiguous_clean_segments"))
    isolated = prep.prepare_continuous(recording, low_hz=1, high_hz=50, notch_hz=50, preprocessing_spec=spec)
    assert ordinary.contract.identity != isolated.contract.identity
    np.testing.assert_allclose(ordinary.data, isolated.data, rtol=1e-12, atol=1e-18)
    assert prep.prepare_continuous(recording, low_hz=1, high_hz=50, notch_hz=50, preprocessing_spec=spec) is isolated


def test_real_edf_pipeline_never_filters_rejected_impulse_into_valid_data(tmp_path):
    recordings, clean, prep, data = imported_fixture(tmp_path)
    data[1980:2020] = .001
    path = _write_edf(tmp_path / "dirty.edf", data, ("F3", "F4"), 200)
    dirty = recordings.create_imported_recording("dirty.edf", ".edf", path.read_bytes())
    request = PacAnalyzeRequest(window_s=20, channels=["F3"], phase_freqs_hz=[6], amp_freqs_hz=[32],
        n_surrogates=20, preprocessing={"artifact_rejection": {
            "policy": "reject", "peak_to_peak_uv": 300, "muscle_zscore_threshold": None,
            "manual_segments": [{"start_sample": 1980, "end_sample": 2020}]}})
    service = PacService(recordings, prep)
    before, after = (service.analyze(r.id, request) for r in (clean, dirty))
    assert before.channels == after.channels
    assert before.provenance["effective_evidence"]["effective_clean_duration_s"] == 19.8
    assert before.provenance["source_sha256"] != after.provenance["source_sha256"]
    assert before.provenance["preprocessing_scope"] == "contiguous_clean_segments"


def test_auxiliary_reference_shares_rejection_boundaries(monkeypatch):
    import app.services.preprocessing.artifact_references as module
    monkeypatch.setattr("app.services.recordings.recording_channel_roles.dedicated_reference_sources", lambda *a: ())
    monkeypatch.setattr("app.services.recordings.recording_channel_roles.source_identity_lookup", lambda *a: {"eog": "dedicated_eog"})
    values = signal()
    rejected = np.zeros(len(values), dtype=bool)
    rejected[1980:2020] = True

    class Session:
        sample_count, sampling_rate_hz, channel_names = len(values), 200, ("EOG",)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read_samples(self, start, end, *args, **kwargs):
            return SimpleNamespace(values_v=values[start:end])

    recordings = SimpleNamespace(open_access_session=lambda *a, **kw: Session())
    spec = SimpleNamespace(eog_channels=("EOG",), ecg_channels=(), method="eog_regression")
    filters = ScientificFilterSpec(1, 50, 50, scope="contiguous_clean_segments")
    outputs = []
    for dirty in (False, True):
        if dirty:
            values[rejected] = .01
        owner = MappedArrays()
        try:
            with module.prepare_artifact_references(recordings, object(), spec, sample_count=len(values),
                    sfreq=200, filters=filters, allocate=owner.allocate, release=owner.release,
                    rejected_rows=rejected) as refs:
                outputs.append(refs.values_v.copy())
        finally:
            owner.close()
    np.testing.assert_array_equal(outputs[0], outputs[1])
    assert np.isnan(outputs[0][rejected]).all()


def test_waiting_for_shared_preparation_is_cooperatively_cancellable():
    cache = AnalysisPreprocessCache()
    pending = Future()
    cache._inflight[("recording", "identity")] = pending
    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls >= 3:
            raise CancelledError()

    with pytest.raises(CancelledError):
        cache.get_or_create("recording", "identity", lambda: pytest.fail("must join existing work"), check_cancelled=check)
    assert not pending.done() and cache._inflight[("recording", "identity")] is pending


def test_shared_preparation_completion_at_timeout_boundary_returns_valid_result():
    from app.services.preprocessing.analysis_preprocess_cache import PreprocessedRecording

    value = PreprocessedRecording(np.ones((10, 1)), 200, ("F3",))

    class CompletingFuture(Future):
        def result(self, timeout=None):
            if not self.done():
                self.set_result(value)
                raise TimeoutError()
            return super().result(timeout=timeout)

    cache = AnalysisPreprocessCache()
    cache._inflight[("recording", "identity")] = CompletingFuture()
    assert cache.get_or_create("recording", "identity", lambda: pytest.fail("unexpected owner")) is value


def test_api_invalid_frequencies_are_422_without_entering_service():
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.include_router(router)
    app.state.pac_service = SimpleNamespace(analyze=lambda *a, **kw: pytest.fail("invalid request reached science"))
    with TestClient(app) as client:
        for frequency in ("0", "NaN", "Infinity"):
            response = client.post("/api/recordings/invalid/pac/analyze",
                content='{"phase_freqs_hz":[' + frequency + ']}' , headers={"Content-Type": "application/json"})
            # Finite JSON numbers fail model validation before the endpoint.
            # Non-standard JSON NaN/Infinity are also rejected, never sent to science.
            assert response.status_code == 422
