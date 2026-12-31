import json

import pytest

from app.services.recordings.recording_access import RecordingAccessError
from app.services.analysis.sleep_staging_service import SleepStagingService

from test_recording_import import _client, _edf_bytes


def test_saved_auxiliary_details_drive_sleep_channel_options(tmp_path):
    client, service, _ = _client(tmp_path)
    source = _edf_bytes(tmp_path / "sample.edf", ("Fp1", "EMG1"), sample_frequency=100, sample_count=6000)
    saved = client.post("/api/recordings/import", files={"file": ("sample.edf", source)})
    assert saved.status_code == 201, saved.text
    rid = saved.json()["id"]
    url = f"/api/recordings/{rid}/channel-settings"
    draft = client.get(url).json()
    options = SleepStagingService(service)
    before = options.get_options(rid)
    assert not before.eog_channels and not before.emg_channels

    rows = [
        dict(RawLabel="Fp1", ScientificLabel="Fp1", DisplayName="Fp1", Role="eeg",
             ShowInReview=True, SecondaryUses=["eog_proxy"]),
        dict(RawLabel="EMG1", ScientificLabel="EMG1", DisplayName="EMG1", Role="emg",
             ShowInReview=False, Site="chin"),
    ]
    response = client.put(url, json=dict(draft, rows=rows))
    assert response.status_code == 200 and response.json()["scientific_change"], response.text
    reopened = client.get(url).json()["rows"]
    assert reopened[0]["role"] == "eeg" and reopened[0]["use_as_eog_proxy"]
    assert reopened[1]["site"] == "chin" and not reopened[1]["visible"]
    after = options.get_options(rid)
    assert [candidate.name for candidate in after.eeg_channels] == ["Fp1"]
    assert after.eog_channels[0].name == "Fp1" and after.eog_channels[0].is_eog_proxy
    assert [candidate.name for candidate in after.emg_channels] == ["EMG1"]

    rows[1]["SecondaryUses"] = ["eog_proxy"]
    rejected = client.put(url, json=dict(draft, rows=rows, revision=response.json()["revision"]))
    assert rejected.status_code == 422 and rejected.json()["code"] == "CHANNEL_IDENTITY_INVALID"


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
