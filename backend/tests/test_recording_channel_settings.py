import json

import pytest

from app.services.recordings.recording_access import RecordingAccessError

from test_recording_import import _client, _edf_bytes


def test_edit_channel_reference_and_visibility_without_reimport(tmp_path):
    client, service, _ = _client(tmp_path)
    source = _edf_bytes(tmp_path / "sample.edf")
    result = client.post("/api/recordings/import", files={"file": ("sample.edf", source)}).json()
    rid = result["id"]
    url = f"/api/recordings/{rid}/channel-settings"
    draft = client.get(url).json()
    assert not draft["declare_shared_reference"]
    rows = [dict(RawLabel=r["suggestion"]["label"], ScientificLabel=r["name"], DisplayName=r["name"],
                 Role=r["role"], ShowInReview=r["visible"]) for r in draft["rows"]]
    draft.update(rows=rows, declare_shared_reference=True)
    rows[0].update(ScientificLabel="Pz", DisplayName="Pz")
    assert client.put(url, json=draft).status_code == 422
    rows[0].update(ScientificLabel="Cz", DisplayName="Cz")
    response = client.put(url, json=draft)
    assert response.status_code == 200, response.text
    assert response.json()["scientific_change"]
    assert client.put(url, json=draft).status_code == 409
    saved = client.get(url).json()
    assert saved["declare_shared_reference"] and saved["rows"][0]["name"] == "Cz"
    current = service.require_recording(rid)
    assert current.raw_channel_labels == ("Fz", "Pz")
    assert any(m["id"].startswith("input-") for m in current.montage_catalogue)
    rows[1]["ShowInReview"] = False
    draft["revision"] = saved["revision"]
    assert not client.put(url, json=draft).json()["scientific_change"]
    assert not client.get(url).json()["rows"][1]["visible"]
    assert service.require_recording(rid).import_version == current.import_version
    draft.update(revision=2, declare_shared_reference=False)
    with service.open_access_session(current, scientific_channels=False) as session:
        session.read_samples(0, 2)
        assert client.put(url, json=draft).json()["scientific_change"]
        with pytest.raises(RecordingAccessError, match="通道配置已更新"):
            session.read_samples(0, 2)
    final = service.require_recording(rid)
    assert "ImportReferenceDeclaration" not in json.loads(final.import_channel_configuration_snapshot_json)
    assert (service.storage_dir / final.stored_name).read_bytes() == source
