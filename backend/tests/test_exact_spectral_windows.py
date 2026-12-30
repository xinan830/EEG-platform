"""Exercise the actual ensure/poll HTTP path, including persistent window identity."""

import json
import sqlite3
import time

import numpy as np
import pytest

from on_demand_fixtures import configure_api


@pytest.fixture
def api(tmp_path):
    client, recording, windows, _, _ = configure_api(tmp_path, duration_s=120, labels=["F3", "F4"])
    try:
        yield client, recording, windows
    finally:
        windows.close(wait=True)
        client.close()


def request(recording, algorithm, start=50, end=90):
    config = {"algorithm_id": algorithm, "mode": "exact", "time": {"start_s": start, "end_s": end},
              "notch_hz": 50}
    if algorithm != "psd":
        config["channel"] = "F4-REF"
    if algorithm != "stft":
        config["channels"] = ["F4-REF", "F3-REF"]
    return {"recording_id": recording.id, "algorithm_id": algorithm, "config": config,
            "cursor_sample": round(end * recording.sfreq)}


def ensure(client, payload):
    response = client.post("/api/analysis-windows/ensure", json=payload)
    assert response.status_code in (200, 202), response.text
    value = response.json()
    deadline = time.monotonic() + 10
    while value["state"] in ("queued", "preparing_source", "computing_window"):
        assert time.monotonic() < deadline, value["state"]
        time.sleep(.02)
        value = client.get("/api/analysis-windows/" + value["window_id"]).json()
    assert value["state"] == "ready", value.get("failure")
    return value


@pytest.mark.parametrize("algorithm", ["rbp", "psd", "stft"])
def test_exact_link_and_dynamic_compatibility(api, algorithm):
    client, recording, windows = api
    for start, end in [(50, 90), (1.125, 16.125), (50.005, 90.375), (0, 120), (116, 120), (.015, 4.015)]:
        payload = request(recording, algorithm, start, end)
        value = ensure(client, payload)
        bounds = value["range"]
        assert (bounds["start_sample"], bounds["end_sample"]) == (round(start * 200), round(end * 200))
        assert (bounds["start_s"], bounds["end_s"]) == pytest.approx((start, end))
        config = json.loads(value["scientific_configuration_json"])["config"]
        assert config["mode"] == "exact"
        assert value["result"]["arrays"]
        if (start, end) == (50, 90):
            session = windows.repository.get_session(value["session_id"])
            recovered = ensure(client, {**payload, "config": session.configuration})
            assert recovered["window_id"] == value["window_id"]
            if algorithm == "stft":
                assert len(value["result"]["arrays"]["power_linear"]) == 37

    # Identical inputs and 20 s coverage must give the same science via either planner.
    payload = request(recording, algorithm, 50, 70)
    exact = ensure(client, payload)
    payload["config"].update(mode="dynamic", dynamic_window_s=20, refresh_step_s=1)
    dynamic = ensure(client, payload)
    assert exact["window_id"] != dynamic["window_id"]
    for name, values in exact["result"]["arrays"].items():
        np.testing.assert_allclose(values, dynamic["result"]["arrays"][name], rtol=1e-10)


def test_invalid_intervals_never_enqueue(api):
    client, recording, windows = api
    cases = [
        ("rbp", 50, 90, {}, 17999),
        ("psd", 0, 3.995, {}, 799),
        ("stft", 50, 121, {}, 24200),
        ("rbp", 50, 90, {"dynamic_window_s": 20}, 18000),
        ("rbp", 50, 90, {"mode": "dynamic", "dynamic_window_s": 40}, 18000),
        ("faa", 50, 90, {"f4_channel": "F3-REF"}, 18000),
    ]
    for algorithm, start, end, overrides, cursor in cases:
        payload = request(recording, algorithm, start, end)
        payload["config"].update(overrides)
        payload["cursor_sample"] = cursor
        response = client.post("/api/analysis-windows/ensure", json=payload)
        assert response.status_code == 422, response.text
        error = response.json()
        assert error["code"] in {"WINDOW_REQUEST_INVALID", "WINDOW_CURSOR_INVALID"}
        assert error["message"] and error["request_id"]
    with sqlite3.connect(windows.repository.database_path) as db:
        assert db.execute("SELECT COUNT(*) FROM dynamic_analysis_sessions").fetchone()[0] == 0


def test_import_reference_survives_reopen_and_drives_psd_topomap(api, tmp_path):
    import pyedflib
    from app.api.recordings import router
    from app.api.topomap import dynamic_router
    from app.services.analysis.results.topomap import TopomapService
    from app.services.recordings.recordings import RecordingService

    client, _, windows = api
    recordings = windows.recordings
    client.app.state.recording_service = recordings
    client.app.state.topomap_service = TopomapService(client.app.state.result_service, client.app.state.run_service, windows)
    client.app.include_router(router)
    client.app.include_router(dynamic_router)
    eeg_labels = ["EEG F3", "EEG Cz", "EEG Pz", "EEG Fp1", "EEG F7", "EEG Fp2", "EEG F8", "M1", "M2"]
    extra_roles = {"EKG1": "ecg", "EMG1": "emg", "PG1": "unconfirmed", "SPO2": "unconfirmed"}
    labels = [*eeg_labels, *extra_roles]
    source = tmp_path / "shared.edf"
    with pyedflib.EdfWriter(str(source), len(labels), pyedflib.FILETYPE_EDFPLUS) as writer:
        writer.setSignalHeaders([
            dict(label=label, dimension="%" if label == "SPO2" else "uV",
                 sample_frequency=200, physical_min=-100, physical_max=100,
                 digital_min=-32768, digital_max=32767, transducer="", prefilter="")
            for label in labels
        ])
        time_s = np.arange(2000) / 200
        writer.writeSamples([(index + 1) * np.sin(2 * np.pi * (3 + index) * time_s) for index in range(len(labels))])
    files = {"file": (source.name, source.read_bytes())}
    rows = [dict(RawLabel=label, Role=extra_roles.get(label, "eeg"), ScientificLabel=label.removeprefix("EEG "),
                 DisplayName=label.removeprefix("EEG "), ShowInReview=label != "EEG Cz") for label in labels]

    def upload(declared):
        return client.post("/api/recordings/import", files=files, data={
            "channel_configuration_snapshot_json": json.dumps({
                "ImportSignalRows": rows, "DeclareSharedReference": declared,
            }),
        })

    undecided = upload(False)
    assert undecided.status_code == 201, undecided.text
    assert not any(entry["id"].startswith("input-") for entry in undecided.json()["montage_catalogue"])
    imported = upload(True)
    assert imported.status_code == 201, imported.text
    recording_id = imported.json()["id"]
    snapshot = json.loads(imported.json()["import_channel_configuration_snapshot_json"])
    assert snapshot["ImportReferenceDeclaration"]["source_sha256"] == imported.json()["source_sha256"]
    rows[1].update(ScientificLabel="F3", DisplayName="duplicate F3")
    rejected = upload(True)
    assert rejected.status_code == 422
    reopened_service = RecordingService(recordings.storage_dir, recordings.database_path)
    reopened = reopened_service.require_recording(recording_id)
    assert [entry["id"] for entry in reopened.montage_catalogue] == [
        entry["id"] for entry in client.get(f"/api/recordings/{recording_id}").json()["montage_catalogue"]
    ]
    outputs_by_kind = {entry.get("derivation_kind"): entry for entry in reopened.montage_catalogue}
    eeg_names = tuple(label.removeprefix("EEG ") for label in eeg_labels)
    avg = outputs_by_kind["average"]
    assert tuple(avg["average_reference_labels"]) == eeg_names
    for entry in outputs_by_kind.values():
        assert set(entry["source_mapping"]).isdisjoint(extra_roles)
    with reopened_service.open_access_session(reopened) as raw:
        raw_eeg = raw.read_samples(0, 40, eeg_names).values_v
    with reopened_service.open_access_session(reopened, analysis_montage_id=avg["id"]) as derived:
        np.testing.assert_allclose(
            derived.read_samples(0, 40).values_v, raw_eeg - raw_eeg.mean(axis=1, keepdims=True), atol=1e-18, rtol=0,
        )
    for kind in (None, "average", "linked_ears", "longitudinal_bipolar"):
        montage = outputs_by_kind[kind]
        labels = [output["id"] for output in montage["outputs"]]
        payload = request(reopened, "psd", 0, 8)
        payload["config"].update(
            channels=labels, analysis_montage_id=montage["id"], analysis_montage_revision=montage["revision"],
            analysis_montage_fingerprint=montage["fingerprint"],
            analysis_montage_outputs=[{"output": output["id"], "role": output["role"]} for output in montage["outputs"]],
        )
        window = ensure(client, payload)
        response = client.get(f"/api/analysis-windows/{window['window_id']}/topomap",
                              params={"field_ids": "psd.band-mean-density.delta"})
        assert response.status_code == 200, response.text
        result = response.json()
        field = result["fields"][0]
        if kind == "longitudinal_bipolar":
            assert field["failure"]["code"] == "TOPOMAP_COMMON_REFERENCE_REQUIRED"
        else:
            assert result["status"] == "ready", field
            assert len(field["included_channels"]) == 7
