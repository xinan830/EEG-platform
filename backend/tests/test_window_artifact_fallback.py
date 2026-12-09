"""Interrupted or incompatible derived results never become successful reads."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.results import router
from app.models.run import AnalysisRun, RunStatus
from app.persistence.clock import utc_now
from app.persistence.repositories.run import RunRepository
from app.services.analysis.runs.artifacts import ArtifactIntegrityError, ArtifactStore, WindowIndexUnavailable


@pytest.fixture
def saved(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    now = utc_now()
    repository.create(AnalysisRun(
        run_id="run", recording_id="recording", analysis_type="official_algorithm",
        status=RunStatus.QUEUED, scientific_version="test-v1", implementation_version="test",
        config={}, config_sha256="config", cache_key="cache", requested_range={"start_s": 0, "end_s": 8},
        channel_mapping={"channels": ["Fz"]}, reference={}, filters={}, window={}, quality_rules={},
        environment={}, created_at=now, updated_at=now,
    ))
    store = ArtifactStore(repository, tmp_path / "artifacts")
    artifact = store.write_npz("run", "official_algorithm", {
        "axis_frequency_hz": np.array([1.0, 2.0]), "psd": np.array([[1.0, 2.0], [3.0, 4.0]]),
    }, "V^2/Hz", window_ranges=[
        {"start_sample": 0, "end_sample": 400}, {"start_sample": 200, "end_sample": 600},
    ])
    index_path = (store.root / artifact.relative_path).with_suffix(".npz.windows.json")
    return store, artifact, index_path


def _damage(saved, defect):
    store, artifact, path = saved
    index = json.loads(path.read_text(encoding="utf-8"))
    if defect == "missing_index":
        path.unlink()
    elif defect == "partial_index":
        path.write_text('{"format":', encoding="utf-8")
    elif defect == "not_object":
        path.write_text("[]", encoding="utf-8")
    elif defect in {"stale", "incompatible"}:
        index["artifact_sha256" if defect == "stale" else "format"] = "old"
        path.write_text(json.dumps(index), encoding="utf-8")
    elif defect == "wrong_row":
        if index["format"].endswith("chunked"):
            index["chunks"][0]["start_window"] = 1
        else:
            index["windows"][0]["window_index"] = 1
        path.write_text(json.dumps(index), encoding="utf-8")
    else:
        if defect.endswith("axes"):
            relative = index["static_path"]
        elif index["format"].endswith("chunked"):
            relative = index["chunks"][0]["path"]
        else:
            relative = index["windows"][0]["path"]
        file = store.root / relative
        if defect.startswith("missing"):
            file.unlink()
        else:
            file.write_bytes(b"interrupted-npz")


@pytest.mark.parametrize("defect", [
    "missing_index", "partial_index", "not_object", "stale", "incompatible", "wrong_row",
    "missing_chunk", "corrupt_chunk", "missing_axes", "corrupt_axes",
])
def test_derived_artifact_damage_returns_structured_cache_miss(saved, defect):
    store, artifact, _ = saved
    canonical = (store.root / artifact.relative_path).read_bytes()
    _damage(saved, defect)

    def read(_run_id, **_cursor):
        store.read_window(artifact, 0)
        return store.read_window_axes(artifact)

    app = FastAPI()
    app.include_router(router)
    app.state.result_service = SimpleNamespace(window_preview=read)
    with TestClient(app) as client:
        response = client.get("/api/runs/run/window-preview?cursor_sample=400")
    assert response.status_code == 409
    code = response.json()["code"]
    assert code == ("ARTIFACT_INTEGRITY_FAILED" if defect.startswith("corrupt") else "RESULT_WINDOW_INDEX_UNAVAILABLE")
    assert (store.root / artifact.relative_path).read_bytes() == canonical
    np.testing.assert_array_equal(store.read_npz(artifact)["psd"], [[1, 2], [3, 4]])


@pytest.mark.parametrize("defect", ["stale", "incompatible", "partial_index", "not_object"])
def test_axis_reader_independently_validates_index(saved, defect):
    store, artifact, _ = saved
    _damage(saved, defect)
    with pytest.raises(WindowIndexUnavailable):
        store.read_window_axes(artifact)


def test_missing_canonical_artifact_fails_full_preview_verification(saved):
    store, artifact, _ = saved
    (store.root / artifact.relative_path).unlink()
    with pytest.raises(ArtifactIntegrityError):
        store.read_npz(artifact)


def test_large_window_evidence_json_is_compressed_below_axis_limit(tmp_path: Path):
    import zipfile

    repository = RunRepository(tmp_path / "runs.sqlite3")
    now = utc_now()
    repository.create(AnalysisRun(
        run_id="run-big", recording_id="recording", analysis_type="official_algorithm",
        status=RunStatus.QUEUED, scientific_version="test-v1", implementation_version="test",
        config={}, config_sha256="config", cache_key="cache", requested_range={"start_s": 0, "end_s": 8},
        channel_mapping={"channels": ["Fz"]}, reference={}, filters={}, window={}, quality_rules={},
        environment={}, created_at=now, updated_at=now,
    ))
    store = ArtifactStore(repository, tmp_path / "artifacts")
    large_json = json.dumps([{"i": i, "text": "artifact_segment_valid_payload_" * 1000} for i in range(160)])
    evidence_array = np.asarray(large_json)
    assert evidence_array.nbytes > store.MAX_AXIS_BYTES
    artifact = store.write_npz("run-big", "official_algorithm", {
        "axis_frequency_hz": np.array([1.0, 2.0]),
        "psd": np.array([[1.0, 2.0], [3.0, 4.0]]),
        "window_evidence_json": evidence_array,
    }, "V^2/Hz", window_ranges=[
        {"start_sample": 0, "end_sample": 400}, {"start_sample": 200, "end_sample": 600},
    ])
    with zipfile.ZipFile(store.root / artifact.relative_path) as archive:
        info_by_name = {item.filename: item for item in archive.infolist()}
        assert info_by_name["psd.npy"].compress_type == zipfile.ZIP_STORED
        assert info_by_name["window_evidence_json.npy"].compress_type == zipfile.ZIP_DEFLATED
    index = json.loads(store._window_index_path(artifact).read_text(encoding="utf-8"))
    axes_path = store.root / index["static_path"]
    assert axes_path.stat().st_size < 1024 * 1024
    loaded = store.read_window_axes(artifact)
    assert str(np.asarray(loaded["window_evidence_json"]).item()) == large_json


def test_legacy_uncompressed_axes_sidecar_auto_compacts_when_verified_and_rejects_corrupt(tmp_path: Path):
    repository = RunRepository(tmp_path / "runs.sqlite3")
    now = utc_now()
    repository.create(AnalysisRun(
        run_id="run-legacy", recording_id="recording", analysis_type="official_algorithm",
        status=RunStatus.QUEUED, scientific_version="test-v1", implementation_version="test",
        config={}, config_sha256="config", cache_key="cache", requested_range={"start_s": 0, "end_s": 8},
        channel_mapping={"channels": ["Fz"]}, reference={}, filters={}, window={}, quality_rules={},
        environment={}, created_at=now, updated_at=now,
    ))
    store = ArtifactStore(repository, tmp_path / "artifacts")
    large_json = json.dumps([{"i": i, "text": "legacy_uncompressed_evidence_" * 1000} for i in range(160)])
    artifact = store.write_npz("run-legacy", "official_algorithm", {
        "axis_frequency_hz": np.array([1.0, 2.0]),
        "psd": np.array([[1.0, 2.0], [3.0, 4.0]]),
        "window_evidence_json": np.asarray(large_json),
    }, "V^2/Hz", window_ranges=[
        {"start_sample": 0, "end_sample": 400}, {"start_sample": 200, "end_sample": 600},
    ])
    index_path = store._window_index_path(artifact)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    axes_path = store.root / index["static_path"]

    # Overwrite axes.npz with uncompressed np.savez (>16 MB) and update static_sha256 to simulate pre-fix cache.
    np.savez(axes_path, axis_frequency_hz=np.array([1.0, 2.0]), window_evidence_json=np.asarray(large_json))
    assert axes_path.stat().st_size > store.MAX_AXIS_BYTES
    index["static_sha256"] = store._sha256_file(axes_path)
    index_path.write_text(json.dumps(index), encoding="utf-8")

    healed = store.read_window_axes(artifact)
    assert str(np.asarray(healed["window_evidence_json"]).item()) == large_json
    assert axes_path.stat().st_size < store.MAX_AXIS_BYTES

    # Corrupt a >16 MB axes.npz (wrong SHA-256) and ensure integrity check still rejects it.
    np.savez(axes_path, axis_frequency_hz=np.array([1.0, 2.0]), window_evidence_json=np.asarray(large_json))
    with pytest.raises(ArtifactIntegrityError):
        store.read_window_axes(artifact)
