from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.workspace.projects import ProjectService
from app.services.recordings.recordings import RecordingService
from app.models.research_project import ProjectCreateRequest
from app.persistence import get_schema_version, migrate_database


def _client(tmp_path: Path) -> tuple[TestClient, str]:
    recordings = RecordingService(tmp_path / "recordings", tmp_path / "platform.sqlite3")
    recording = recordings.create_recording("source.edf", ".edf", b"project-source")
    app.state.recording_service = recordings
    app.state.project_service = ProjectService(tmp_path / "platform.sqlite3")
    return TestClient(app), recording.id


def test_project_hierarchy_uses_internal_subject_code_and_session_recording(tmp_path: Path):
    client, recording_id = _client(tmp_path)
    project = client.post("/api/projects", json={"name": "Attention study", "description": "local only"})
    assert project.status_code == 201
    project_id = project.json()["project_id"]

    subject = client.post(f"/api/projects/{project_id}/subjects", json={"local_code": "S-001", "sex": "female"})
    condition = client.post(f"/api/projects/{project_id}/conditions", json={"code": "rest", "label": "eyes open"})
    session = client.post(f"/api/projects/{project_id}/sessions", json={
        "subject_id": subject.json()["subject_id"], "condition_id": condition.json()["condition_id"],
        "recording_id": recording_id, "label": "baseline", "age_at_recording_years": 25,
    })

    assert session.status_code == 201
    assert session.json()["age_at_recording_years"] == 25
    assert client.get(f"/api/projects/{project_id}/sessions").json()[0]["subject_sex"] == "female"
    assert client.get(f"/api/projects/{project_id}/recordings").json()["recording_ids"] == [recording_id]
    assert client.get(f"/api/projects/{project_id}/sessions").json()[0]["recording_id"] == recording_id


def test_project_accepts_optional_name_rejects_unrelated_pii_and_duplicate_code(tmp_path: Path):
    client, _ = _client(tmp_path)
    project_id = client.post("/api/projects", json={"name": "Study"}).json()["project_id"]
    assert client.post(f"/api/projects/{project_id}/subjects", json={"local_code": "S-1", "address": "private"}).status_code == 422
    assert client.post(f"/api/projects/{project_id}/subjects", json={"local_code": "S-1", "name": "自填姓名"}).status_code == 201
    duplicate = client.post(f"/api/projects/{project_id}/subjects", json={"local_code": "S-1"})
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "SUBJECT_CODE_CONFLICT"


def test_session_cannot_cross_project_boundaries(tmp_path: Path):
    client, recording_id = _client(tmp_path)
    first = client.post("/api/projects", json={"name": "First"}).json()["project_id"]
    second = client.post("/api/projects", json={"name": "Second"}).json()["project_id"]
    subject_id = client.post(f"/api/projects/{first}/subjects", json={"local_code": "S-1"}).json()["subject_id"]

    response = client.post(f"/api/projects/{second}/sessions", json={"subject_id": subject_id, "recording_id": recording_id})

    assert response.status_code == 404
    assert response.json()["code"] == "PROJECT_REFERENCE_NOT_FOUND"


def test_desktop_project_resolution_is_idempotent(tmp_path: Path):
    client, _ = _client(tmp_path)
    desktop_id = "desktop-project-stable-id"
    payload = {"name": "Desktop project", "description": "local project"}

    first = client.put(f"/api/projects/desktop/{desktop_id}", json=payload)
    second = client.put(f"/api/projects/desktop/{desktop_id}", json=payload)

    assert first.status_code == second.status_code == 200
    assert first.json()["project_id"] == second.json()["project_id"] == desktop_id
    assert [item["project_id"] for item in client.get("/api/projects").json()] == [desktop_id]


def test_project_migration_is_repeatable(tmp_path: Path):
    database = tmp_path / "migration.sqlite3"
    service = ProjectService(database)
    existing = service.create(ProjectCreateRequest(name="Existing"))

    assert migrate_database(database) == migrate_database(database)
    assert get_schema_version(database) >= 6
    assert service.get(existing.project_id) == existing


def test_list_projects_reports_active_imported_recording_count(tmp_path: Path):
    from app.models.recording import RecordingSummary

    client, edf_id = _client(tmp_path)
    recordings = app.state.recording_service
    bdf_id = recordings.create_recording("second.bdf", ".bdf", b"bdf-source").id
    wpf_id = recordings._catalog.register_wpf_source(RecordingSummary(
        id="wpf-rec-1", original_name="wpf-rec", stored_name="wpf:local",
        extension=".wpf", created_at="2026-12-30T00:00:00Z", sfreq=250.0,
        duration_s=10.0, channels=("F3",), source_sha256="a" * 64,
        file_size_bytes=128, raw_channel_labels=("F3",), canonical_channel_labels=("F3",),
        channel_types=("eeg",), channel_units=("V",), import_version="wpf-raw-v1",
    ))

    first_id = client.post("/api/projects", json={"name": "Study A"}).json()["project_id"]
    second_id = client.post("/api/projects", json={"name": "Study B"}).json()["project_id"]

    active_edf = client.post(f"/api/projects/{first_id}/sessions", json={"recording_id": edf_id, "label": "edf"}).json()
    client.post(f"/api/projects/{first_id}/sessions", json={"recording_id": bdf_id, "label": "bdf"})
    client.post(f"/api/projects/{first_id}/sessions", json={"recording_id": wpf_id, "label": "wpf"})
    client.post(f"/api/projects/{second_id}/sessions", json={"recording_id": edf_id, "label": "edf-b"})

    by_id = {item["project_id"]: item["imported_recording_count"] for item in client.get("/api/projects").json()}
    assert by_id == {first_id: 2, second_id: 1}
    assert client.get(f"/api/projects/{first_id}").json()["imported_recording_count"] == 2

    assert client.post(f"/api/projects/{first_id}/sessions/{active_edf['session_id']}/trash").status_code == 200
    by_id_after = {item["project_id"]: item["imported_recording_count"] for item in client.get("/api/projects").json()}
    assert by_id_after == {first_id: 1, second_id: 1}
    assert client.get(f"/api/projects/{first_id}").json()["imported_recording_count"] == 1
