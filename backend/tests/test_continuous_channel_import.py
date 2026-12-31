import hashlib
import json

import numpy as np
import pyedflib
import pytest
from scipy.io import savemat

from test_recording_import import _client, _edf_bytes
from app.services.recordings.recording_input_state import get_recording_input_state


@pytest.mark.parametrize("layout", ["continuous_mat", "eeglab_set"])
def test_continuous_import_retains_time_order_and_units(tmp_path, layout):
    client, service, _ = _client(tmp_path)
    data = np.vstack([np.arange(256), -np.arange(256)]).astype(float)
    path = tmp_path / "input.mat"
    if layout == "continuous_mat":
        payload = dict(data=data, fs=128, labels=np.array(["F3", "F4"], dtype=object),
                       events=np.array([[0.25, 0.125, "A"]], dtype=object))
    else:
        payload = dict(EEG=dict(data=data, srate=128, nbchan=2, trials=1, pnts=256,
                                chanlocs=[dict(labels="F3"), dict(labels="F4")],
                                event=dict(type="A", latency=33, duration=16)))
    savemat(path, payload)
    res = client.post(f"/api/recordings/continuous/convert?layout={layout}&unit=uV", content=path.read_bytes())
    assert res.status_code == 200, res.text[:200]
    provenance = json.loads(res.headers["X-Conversion-Provenance"])
    assert provenance["source_format"] == layout
    out = tmp_path / "test.bdf"
    out.write_bytes(res.content)
    with pyedflib.EdfReader(str(out)) as f:
        assert f.getSignalLabels() == ["F3", "F4"]
        assert f.getSampleFrequency(0) == 128
        np.testing.assert_allclose(f.readSignal(1), data[1], atol=0.001)
        t, d, name = f.readAnnotations()
        assert list(t) == [0.25] and list(d) == [0.125] and list(name) == ["A"]
    rows = [dict(RawLabel=v, ScientificLabel=v, DisplayName=v, ShowInReview=True, Role="eeg") for v in ["F3","F4"]]
    config = dict(ConversionProvenance=provenance, ImportSignalRows=rows)
    saved = client.post("/api/recordings/import", files={"file": ("test.bdf", res.content)},
                        data={"channel_configuration_snapshot_json": json.dumps(config)})
    assert saved.status_code == 201, saved.text[:200]
    rec = service.require_recording(saved.json()["id"])
    assert json.loads(rec.import_channel_configuration_snapshot_json)["ConversionProvenance"] == provenance


def test_trigger_and_bipolar_are_not_single_electrodes(tmp_path):
    client, service, _ = _client(tmp_path)
    source = _edf_bytes(tmp_path / "sample.edf", ("Fp1-F7", "STIM"))
    res = client.post("/api/recordings/import", files={"file": ("sample.edf", source)})
    rid = res.json()["id"]
    columns = get_recording_input_state(service, rid)["columns"]
    assert columns[0]["electrode_label"] is None and columns[0]["negative_electrode"] == "F7"
    assert columns[1]["physiological_type"] == "stim" and columns[1]["electrode_label"] is None
    draft = client.get(f"/api/recordings/{rid}/channel-settings").json()
    assert draft["rows"][0]["suggestion"]["electrode"] is None
    assert draft["rows"][0]["suggestion"]["negative_electrode"] == "F7"
    assert draft["rows"][0]["name"] == "Fp1 / F7"
    assert draft["rows"][1]["role"] == "stim"
    rows = [dict(RawLabel=r["suggestion"]["label"], ScientificLabel=r["name"], DisplayName=r["name"],
                 Role=r["role"], ShowInReview=r["visible"]) for r in draft["rows"]]
    url = f"/api/recordings/{rid}/channel-settings"
    assert client.put(url, json=dict(draft, rows=rows)).status_code == 200
    rows[1].update(Role="eeg", ScientificLabel="Cz", DisplayName="Cz")
    assert client.put(url, json=dict(draft, rows=rows, revision=1)).status_code == 422


def test_device_copy_can_reopen_and_requires_bipolar_mapping(tmp_path):
    client, service, _ = _client(tmp_path)
    source = _edf_bytes(tmp_path / "sample.edf", ("Fz", "CH0002"))
    rows = [
        dict(RawLabel="Fz", ScientificLabel="Fz", DisplayName="Fz", ShowInReview=True, Role="eeg"),
        dict(RawLabel="CH0002", ScientificLabel=None, DisplayName=None, ShowInReview=False, Role="unconfirmed"),
    ]
    provenance = dict(
        converter_version="recording-signal-export-v2", source_format="wpf_raw",
        source_sha256="a" * 64, output_sha256=hashlib.sha256(source).hexdigest(),
        source_columns=[
            dict(raw="Fz", label="Fz", stream=0, native=1, kind=1),
            dict(raw="CH0002", label=None, stream=3, native=7, kind=2),
        ],
    )
    saved = client.post(
        "/api/recordings/import", files={"file": ("sample.edf", source)},
        data={"channel_configuration_snapshot_json": json.dumps(
            dict(ConversionProvenance=provenance, ImportSignalRows=rows))},
    )
    assert saved.status_code == 201, saved.text
    recording_id = saved.json()["id"]
    url = f"/api/recordings/{recording_id}/channel-settings"
    draft = client.get(url).json()
    assert draft["rows"][1]["suggestion"]["is_bipolar"]
    rows[1].update(Role="eeg", ScientificLabel="Cz", DisplayName="Cz")
    rejected = client.put(url, json=dict(draft, rows=rows))
    assert rejected.status_code == 422 and rejected.json()["code"] == "DEVICE_STRUCTURE_INVALID"
    rows[1].update(ScientificLabel="C3 / C4", DisplayName="C3 / C4")
    accepted = client.put(url, json=dict(draft, rows=rows))
    assert accepted.status_code == 200, accepted.text
    state = get_recording_input_state(service, recording_id)
    column = state["columns"][1]
    assert column["raw_label"] == "CH0002"
    assert column["stream_index"] == 1 and column["acquisition_stream_index"] == 3
    assert column["electrode_label"] is None
    assert (column["positive_electrode"], column["negative_electrode"]) == ("C3", "C4")


@pytest.mark.parametrize("layout,payload", [
    ("continuous_mat", dict(data=np.ones((2, 500)), labels=["Cz", "Pz"])),
    ("continuous_mat", dict(data=np.ones((500, 2)), labels=["Cz", "Pz"], fs=500)),
    ("continuous_mat", dict(data=np.ones((2, 500)), labels=["Cz", "Cz"], fs=500)),
    ("eeglab_set", dict(EEG=dict(data="other.fdt", trials=1))),
    ("eeglab_set", dict(EEG=dict(data=np.ones((2, 500)), trials=1, srate=500, nbchan=2, pnts=500,
                                  chanlocs=[dict(labels="C3"), dict(labels="C4")],
                                  event=dict(type="boundary", latency=8)))),
])
def test_reject_ambiguous_or_discontinuous_mat(tmp_path, layout, payload):
    client, service, _ = _client(tmp_path)
    path = tmp_path / "input.mat"
    savemat(path, payload)
    res = client.post(f"/api/recordings/continuous/convert?layout={layout}&unit=uV", content=path.read_bytes())
    assert res.status_code == 422
    assert not service.list_recordings()
