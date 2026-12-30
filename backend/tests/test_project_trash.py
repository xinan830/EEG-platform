"""Tests for per-project recording trash (soft delete, restore, purge, empty, isolation)."""

from __future__ import annotations

from pathlib import Path

from tests.test_recording_import import _client, _edf_bytes


def test_project_trash_soft_delete_restore_purge_and_isolation(tmp_path: Path):
    client, recordings, _ = _client(tmp_path)
    p1 = client.put("/api/projects/desktop/trash-a", json={"name": "Project A"}).json()["project_id"]
    p2 = client.put("/api/projects/desktop/trash-b", json={"name": "Project B"}).json()["project_id"]

    imp_a = client.post(
        f"/api/projects/{p1}/recordings/import",
        data={"new_subject_local_code": "S-01"},
        files={"file": ("a.edf", _edf_bytes(tmp_path / "a.edf"))},
    ).json()
    imp_b = client.post(
        f"/api/projects/{p2}/recordings/import",
        data={"new_subject_local_code": "S-02"},
        files={"file": ("b.edf", _edf_bytes(tmp_path / "b.edf"))},
    ).json()
    stored_a = recordings.storage_dir / recordings.require_recording(imp_a["recording_id"]).stored_name
    stored_b = recordings.storage_dir / recordings.require_recording(imp_b["recording_id"]).stored_name

    # Trash A -> hidden from active list, visible in A's trash, raw file retained, B untouched
    trashed = client.post(f"/api/projects/{p1}/sessions/{imp_a['session_id']}/trash")
    assert trashed.status_code == 200 and trashed.json()["trashed_at"] is not None
    assert client.get(f"/api/projects/{p1}/sessions").json() == []
    assert [r["session_id"] for r in client.get(f"/api/projects/{p1}/trash/sessions").json()] == [imp_a["session_id"]]
    assert client.get(f"/api/projects/{p2}/trash/sessions").json() == []
    assert stored_a.is_file()

    # Restore A -> active again, trash empty
    restored = client.post(f"/api/projects/{p1}/trash/sessions/{imp_a['session_id']}/restore")
    assert restored.status_code == 200 and restored.json()["trashed_at"] is None
    assert [r["session_id"] for r in client.get(f"/api/projects/{p1}/sessions").json()] == [imp_a["session_id"]]
    assert client.get(f"/api/projects/{p1}/trash/sessions").json() == []

    # Trash both A and B; empty A -> removes A's unreferenced file, leaves B untouched
    assert client.post(f"/api/projects/{p1}/sessions/{imp_a['session_id']}/trash").status_code == 200
    assert client.post(f"/api/projects/{p2}/sessions/{imp_b['session_id']}/trash").status_code == 200
    emptied = client.post(f"/api/projects/{p1}/trash/empty")
    assert emptied.status_code == 200
    assert emptied.json() == {"deleted_sessions": 1, "deleted_recordings": 1}
    assert not stored_a.exists()
    assert stored_b.is_file()
    assert len(client.get(f"/api/projects/{p2}/trash/sessions").json()) == 1

    # Purge single trashed item in B
    purged = client.delete(f"/api/projects/{p2}/trash/sessions/{imp_b['session_id']}")
    assert purged.status_code == 200 and purged.json()["recording_deleted"] is True
    assert not stored_b.exists()
    assert client.get(f"/api/projects/{p2}/trash/sessions").json() == []
