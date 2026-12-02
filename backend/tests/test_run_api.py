from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.persistence import connect_database
from app.main import app
from app.models.recording import RecordingSummary
from app.models.run import AnalysisRun, RunStatus
from app.persistence.clock import utc_now
from app.persistence.repositories.run import RunRepository
from app.services.recordings.recordings import RecordingService
from app.services.workspace.definitions import DefinitionService
from app.bootstrap import build_builtin_registry
from app.services.analysis.runs.runs import RunService
from app.services.workspace.validations import ValidationService
from app.services.analysis.results.results import ResultService
from tests.access_fixtures import array_access_session


class SyntheticRecordingService(RecordingService):
    def open_access_session(self, recording, *, analysis_montage_id=None):
        sfreq = 200.0
        times = np.arange(10 * int(sfreq)) / sfreq
        values = np.column_stack([
            10e-6 * np.sin(2 * np.pi * 10 * times),
            6e-6 * np.sin(2 * np.pi * 6 * times),
        ])
        return array_access_session(recording, values, sfreq, ["F3", "Fz"])


def _configure_services(tmp_path: Path) -> tuple[TestClient, RecordingSummary]:
    service = SyntheticRecordingService(
        storage_dir=tmp_path / "recordings",
        database_path=tmp_path / "catalog.sqlite3",
    )
    recording = service.create_recording("synthetic.edf", ".edf", b"synthetic-source")
    with connect_database(service.database_path) as connection:
        connection.execute(
            """UPDATE recordings SET sfreq = 200, duration_s = 10, channels_json = '[\"F3\", \"Fz\"]',
               raw_channel_labels_json = '[\"F3\", \"Fz\"]', canonical_channel_labels_json = '[\"F3\", \"Fz\"]',
               channel_types_json = '[\"eeg\", \"eeg\"]', channel_units_json = '[\"V\", \"V\"]' WHERE id = ?""",
            (recording.id,),
        )
    recording = service.require_recording(recording.id)
    app.state.recording_service = service
    app.state.run_service = RunService(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    app.state.validation_service = ValidationService(service.database_path)
    app.state.result_service = ResultService(app.state.run_service, app.state.validation_service)
    app.state.definition_service = DefinitionService(tmp_path / "definitions.sqlite3")
    return TestClient(app), recording


def test_spectrum_run_records_provenance_artifact_and_cache_reuse(tmp_path: Path):
    client, recording = _configure_services(tmp_path)
    request = {
        "recording_id": recording.id,
        "analysis_type": "spectrum",
        "config": {
            "mode": "static",
            "channels": ["Fz", "F3"],
            "time": {"start_s": 0.0, "end_s": 10.0},
        },
    }

    first = client.post("/api/runs", json=request)
    second = client.post("/api/runs", json=request)

    assert first.status_code == 202
    assert first.json()["status"] == "completed"
    assert first.json()["channel_mapping"]["channels"] == ["Fz", "F3"]
    assert first.json()["result_summary"]["artifact_channel_order"] == ["Fz", "F3"]
    assert len(first.json()["result_summary"]["artifacts"]) == 1
    assert second.json()["cache_key"] == first.json()["cache_key"]
    assert second.json()["reused_from_run_id"] == first.json()["run_id"]
    artifacts = client.get(f"/api/runs/{second.json()['run_id']}/artifacts").json()
    assert artifacts[0]["unit"] == "uV^2/Hz"


def test_nested_cache_reuse_resolves_original_artifact_for_preview(tmp_path: Path):
    client, recording = _configure_services(tmp_path)
    request = {
        "recording_id": recording.id,
        "analysis_type": "spectrum",
        "config": {"mode": "static", "channels": ["F3"], "time": {"start_s": 0.0, "end_s": 10.0}},
    }
    first = client.post("/api/runs", json=request).json()
    second = client.post("/api/runs", json=request).json()
    third = client.post("/api/runs", json=request).json()

    assert second["reused_from_run_id"] == first["run_id"]
    assert third["reused_from_run_id"] == first["run_id"]
    assert client.get(f"/api/runs/{third['run_id']}/artifacts").status_code == 200


def test_ensure_run_returns_completed_cache_without_creating_alias(tmp_path: Path):
    client, recording = _configure_services(tmp_path)
    request = {
        "recording_id": recording.id,
        "analysis_type": "spectrum",
        "config": {"mode": "static", "channels": ["F3"], "time": {"start_s": 0.0, "end_s": 10.0}},
    }

    first = client.post("/api/runs", json=request).json()
    ensured = client.post("/api/runs/ensure", json=request)

    assert ensured.status_code == 202
    assert ensured.json()["cache_key"] == first["cache_key"]
    assert ensured.json()["reused_from_run_id"] == first["run_id"]


def test_run_resource_adds_backend_authored_analysis_provenance(tmp_path: Path):
    client, recording = _configure_services(tmp_path)

    response = client.post("/api/runs", json={
        "recording_id": recording.id,
        "analysis_type": "spectrum",
        "config": {"mode": "static", "channels": ["F3"], "time": {"start_s": 0.0, "end_s": 10.0}},
    })

    assert response.status_code == 202
    body = client.get(f"/api/runs/{response.json()['run_id']}").json()
    assert body["analysis_provenance"]["contract_version"] == "analysis-provenance-v1"
    assert body["analysis_provenance"]["config_sha256"] == body["config_sha256"]
    assert body["analysis_provenance"]["welch"]["step_s"] == 2.0


def test_retired_run_is_projected_as_unavailable_but_artifact_metadata_is_readable(tmp_path: Path):
    client, recording = _configure_services(tmp_path)
    created = client.post("/api/runs", json={
        "recording_id": recording.id,
        "analysis_type": "spectrum",
        "config": {"mode": "static", "channels": ["F3"], "time": {"start_s": 0.0, "end_s": 10.0}},
    }).json()
    run_id = created["run_id"]
    repository = RunRepository(app.state.run_service.repository.database_path)
    with connect_database(repository.database_path) as connection:
        connection.execute(
            "UPDATE analysis_runs SET analysis_type = 'official_algorithm', config_json = ?, "
            "config_sha256 = 'legacy', result_summary_json = ? WHERE run_id = ?",
            ('{"algorithm_id":"tnk_biofeedback"}', '{"legacy":"summary"}', run_id),
        )

    listed = client.get(f"/api/runs?recording_id={recording.id}").json()
    detail = client.get(f"/api/runs/{run_id}").json()
    unavailable = client.get(f"/api/runs/{run_id}/result")
    artifacts = client.get(f"/api/runs/{run_id}/artifacts")

    assert listed[0]["status"] == detail["status"] == "completed"
    assert detail["result_summary"] is None
    assert detail["error"]["code"] == "RETIRED_ALGORITHM_UNAVAILABLE"
    assert unavailable.status_code == 410
    assert unavailable.json()["code"] == "RETIRED_ALGORITHM_UNAVAILABLE"
    assert artifacts.status_code == 200 and artifacts.json()
    assert client.get(f"/api/runs/{run_id}/tnk-workbench?cursor_s=10").status_code == 404
    with connect_database(repository.database_path) as connection:
        row = connection.execute(
            "SELECT config_json, result_summary_json FROM analysis_runs WHERE run_id = ?", (run_id,),
        ).fetchone()
    assert tuple(row) == ('{"algorithm_id":"tnk_biofeedback"}', '{"legacy":"summary"}')


def test_run_errors_and_terminal_cancellation_use_stable_codes(tmp_path: Path):
    client, recording = _configure_services(tmp_path)

    missing = client.get("/api/runs/does-not-exist", headers={"X-Request-ID": "run-missing"})
    created = client.post("/api/runs", json={
        "recording_id": recording.id,
        "analysis_type": "spectrum",
        "config": {"channels": ["F3"], "time": {"start_s": 0, "end_s": 4}},
    })
    conflict = client.post(f"/api/runs/{created.json()['run_id']}/cancel")

    assert missing.status_code == 404
    assert missing.json()["code"] == "RUN_NOT_FOUND"
    assert missing.json()["request_id"] == "run-missing"
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "RUN_NOT_CANCELLABLE"


def test_validation_api_persists_pointwise_evidence_and_report_scope(tmp_path: Path):
    client, _recording = _configure_services(tmp_path)
    response = client.post("/api/validations", json={
        "kind": "spectrogram_static_psd_parity",
        "algorithm_version": "offline-spectral-v3",
        "dataset_identity": {"kind": "synthetic"},
        "config_sha256": "ABC123",
        "tolerances": {"rtol": 1e-7, "atol": 1e-9},
        "expected": [1.0, 2.0, 3.0],
        "actual": [1.0, 2.0 + 1e-10, 3.0],
    })

    assert response.status_code == 201
    body = response.json()
    assert body["passed"] is True
    assert body["passed_point_count"] == 3
    report = client.get(f"/api/validations/{body['validation_id']}/report").json()
    assert report["report_schema_version"] == "engineering-validation-report-v1"
    assert report["scope"] == "engineering_validation_only_not_clinical_validation"
    assert "not evidence of clinical validity" in report["interpretation"]


def test_gate_failed_run_uses_null_outputs_and_structured_quality_reasons(tmp_path: Path):
    client, recording = _configure_services(tmp_path)
    service = app.state.recording_service
    service.open_access_session = lambda recording, **_kwargs: array_access_session(
        recording, np.ones((2000, 2)) * 2e-6, 200.0, ["F3", "Fz"],
    )

    response = client.post("/api/runs", json={
        "recording_id": recording.id,
        "analysis_type": "spectrum",
        "config": {"channels": ["F3"], "time": {"start_s": 0, "end_s": 10}},
    })

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "gate_failed"
    assert body["result_summary"]["psd"] is None
    assert "flatline" in body["result_summary"]["quality"]["rejected_reasons"]
    assert body["error"]["code"] == "QUALITY_GATE_FAILED"


def test_unknown_validation_uses_stable_error_code(tmp_path: Path):
    client, _recording = _configure_services(tmp_path)
    response = client.get("/api/validations/missing")

    assert response.status_code == 404
    assert response.json()["code"] == "VALIDATION_NOT_FOUND"
