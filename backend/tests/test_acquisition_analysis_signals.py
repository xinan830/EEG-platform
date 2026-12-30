import hashlib
import json
import struct
from pathlib import Path

import numpy as np
import pytest

from app.models.run import RunCreateRequest
from app.services.recordings.acquisition_analysis_signals import (
    AcquisitionMontageSampleReader, historical_montage_catalogue,
    read_acquisition_signal_view,
)
from app.services.recordings.imported_analysis_signals import (
    imported_montage_catalogue, read_imported_acquisition_signal_view,
)
from app.services.recordings.recordings import RecordingService
from app.bootstrap import build_builtin_registry
from app.services.analysis.runs.runs import RunService
from app.services.recordings.wpf_recording import WpfRecordingError


def fixture_recording(root: Path, rows=None):
    root.mkdir()
    labels = ["F3", "F7", "Cz"]
    snapshot = {
        "Id": "recorded-channel-configuration",
        "DeviceSignature": "ant-layout",
        "HardwareReferenceElectrodeLocation": "REF",
        "HardwareGroundElectrodeLocation": "GND",
        "Channels": [{"NativeChannelIndex": i, "ElectrodeLabel": label, "ExpectedKind": 1}
                     for i, label in enumerate(labels)],
    }
    montage = {
        "Id": "saved-montage", "DeviceSignature": "ant-layout",
        "ChannelConfigurationSnapshot": snapshot,
        "AverageReferenceLabels": labels,
        "DerivedChannels": rows or [row("F7", order=0), row("F3", order=1)],
    }
    manifest = {
        "SessionId": "11111111-1111-1111-1111-111111111111",
        "PayloadFormat": "sample_major_float64_v1_with_receive_utc_ticks_and_per_channel_units",
        "EegSignalUnit": "V", "DeviceId": "device", "DeviceName": "fixture",
        "SamplingRateHz": 200, "SampleCounterChannelIndex": 3,
        "RecordingStartUtc": "2026-09-26T00:00:00+00:00",
        "HardwareConfiguration": {
            "montage_configuration_snapshot_json": json.dumps(montage),
            "channel_configuration_snapshot_json": json.dumps(snapshot),
        },
        "Channels": [{"StreamIndex": i, "NativeChannelIndex": i, "Label": label,
                      "Kind": "Reference", "Unit": "V"} for i, label in enumerate(labels)]
                    + [{"StreamIndex": 3, "NativeChannelIndex": 3, "Label": "Counter",
                        "Kind": "SampleCounter", "Unit": "count"}],
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    t = np.arange(2400) / 200
    values = np.column_stack([20e-6 * np.sin(2 * np.pi * 10 * t),
                              5e-6 * np.sin(2 * np.pi * 6 * t),
                              3e-6 * np.sin(2 * np.pi * 8 * t), np.arange(2400)])
    with (root / "samples-000001.bin").open("wb") as stream:
        stream.write(struct.pack("<qiiq", 0, len(values), 4, 0))
        values.astype("<f8").tofile(stream)
    (root / "recording-summary.json").write_text(json.dumps({
        "status": "completed", "effective_sample_count": len(values), "sampling_rate_hz": 200}))
    (root / "audit.jsonl").write_text('{"type":"completed"}\n')
    return values, manifest


def row(positive, kind=0, negatives=(), order=0):
    suffix = {0: "REF", 1: negatives[0] if negatives else "", 2: "AVG", 3: "PAIR"}[kind]
    return {"Name": f"{positive}-{suffix}", "PositiveLabel": positive,
            "NegativeKind": kind, "NegativeLabels": list(negatives), "DisplayOrder": order}


def test_device_input_state_uses_stream_order_independent_of_native_and_output_order(tmp_path):
    from app.services.recordings.recording_input_state import get_recording_input_state, validate_recording_derived_montage

    root = tmp_path / "device"
    values, manifest = fixture_recording(root, [row("F7", 1, ["F3"]), row("Cz", order=1)])
    for channel in manifest["Channels"]:
        channel["NativeChannelIndex"] += 10
    manifest["Channels"].reverse()
    hardware = manifest["HardwareConfiguration"]
    snapshot = json.loads(hardware["channel_configuration_snapshot_json"])
    for channel in snapshot["Channels"]:
        channel["NativeChannelIndex"] += 10
    profile = json.loads(hardware["montage_configuration_snapshot_json"])
    profile["ChannelConfigurationSnapshot"] = snapshot
    hardware["channel_configuration_snapshot_json"] = json.dumps(snapshot)
    hardware["montage_configuration_snapshot_json"] = json.dumps(profile)
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    service = RecordingService(tmp_path / "signals", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    state = get_recording_input_state(service, recording.id)
    assert [(c["electrode_label"], c["native_channel_index"], c["stream_index"]) for c in state["columns"]] == [
        ("F3", 10, 0), ("F7", 11, 1), ("Cz", 12, 2)]
    assert state["reference_evidence"]["status"] == "explicit"
    checked = validate_recording_derived_montage(service, recording.id, [
        {"name": "F7-F3", "positive": "F7", "negative_kind": "channel", "negative_labels": ["F3"]},
    ])
    assert checked["source_mapping"]["F7"]["native_channel_index"] == 11
    assert checked["source_mapping"]["F7"]["stream_index"] == 1
    with service.open_access_session(recording) as session:
        result = session.read_samples(17, 139, ["F7-F3"]).values_v
    np.testing.assert_allclose(result[:, 0], values[17:139, 1] - values[17:139, 0], atol=1e-18, rtol=0)


def test_registration_exposes_only_saved_outputs_and_preserves_raw(tmp_path):
    root = tmp_path / "recording"
    values, _ = fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    raw = service.register_wpf_recording(str(root))
    derived = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    assert list(raw.channels) == ["F3", "F7", "Cz"]
    assert list(derived.channels) == ["F7-REF", "F3-REF"]
    assert derived.raw_channel_labels == raw.channels
    assert raw.id != derived.id
    assert raw.source_sha256 == derived.source_sha256
    assert len(derived.montage_catalogue) == 1
    catalogue = derived.montage_catalogue[0]
    assert catalogue["is_acquisition_default"] is True
    assert catalogue["fingerprint"]
    assert [item["id"] for item in catalogue["outputs"]] == ["F7-REF", "F3-REF"]
    assert catalogue["outputs"][0]["role"] == "F7"
    assert service.register_wpf_recording(str(root), signal_mode="acquisition_montage").id == derived.id
    reloaded = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    with reloaded.open_access_session(reloaded.require_recording(derived.id)) as session:
        np.testing.assert_array_equal(session.read_samples(3, 25).values_v, values[3:25, [1, 0]])
        np.testing.assert_array_equal(session.read_samples(3, 25, ("F3-REF",)).values_v, values[3:25, [0]])
    with service.open_access_session(derived) as session:
        data = session.read_samples(0, session.sample_count).values_v
        assert list(session.channel_names) == list(derived.channels)
        np.testing.assert_array_equal(data, values[:, [1, 0]])


def test_acquisition_signal_view_cache_is_signature_bound_and_returns_isolated_provenance(tmp_path, monkeypatch):
    import app.services.recordings.acquisition_analysis_signals as module

    root = tmp_path / "recording"
    fixture_recording(root)
    calls = 0
    original = module._read_acquisition_signal_view

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "_read_acquisition_signal_view", counted)
    first = read_acquisition_signal_view(root)
    first.provenance["formulas"].clear()
    second = read_acquisition_signal_view(root)
    assert calls == 1
    assert second.provenance["formulas"]

    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["HardwareConfiguration"]["montage_configuration_snapshot_json"] = json.dumps({
        **json.loads(manifest["HardwareConfiguration"]["montage_configuration_snapshot_json"]),
        "Label": "changed-signature",
    })
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    read_acquisition_signal_view(root)
    assert calls == 2


def test_acquisition_manifest_cache_returns_isolated_data(tmp_path):
    from app.services.recordings.acquisition_analysis_signals import read_acquisition_manifest

    root = tmp_path / "recording"
    _, original = fixture_recording(root)
    first = read_acquisition_manifest(root)
    first["HardwareConfiguration"]["montage_configuration_snapshot_json"] = "corrupted by caller"

    second = read_acquisition_manifest(root)
    assert second["HardwareConfiguration"]["montage_configuration_snapshot_json"] == original[
        "HardwareConfiguration"]["montage_configuration_snapshot_json"]


def test_signal_provenance_contains_one_saved_map_position_per_channel(tmp_path):
    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    hardware = manifest["HardwareConfiguration"]
    recorded = json.loads(hardware["channel_configuration_snapshot_json"])
    montage = json.loads(hardware["montage_configuration_snapshot_json"])
    for snapshot in (recorded, montage["ChannelConfigurationSnapshot"]):
        snapshot["Channels"][0]["ElectrodeLocation"] = {
            "CanonicalSite": "F3", "MapX": -0.3, "MapY": -0.5,
            "SourceId": "mne.colin27_1020", "SourceVersion": "1.12.1",
        }
        snapshot["Channels"][0]["ManualMapPosition"] = {"X": 0.2, "Y": -0.4}
        snapshot["Channels"][1]["ElectrodeLocation"] = {
            "CanonicalSite": "F7", "MapX": -0.7, "MapY": -0.2,
            "SourceId": "mne.colin27_1020", "SourceVersion": "1.12.1",
        }
    hardware["channel_configuration_snapshot_json"] = json.dumps(recorded)
    hardware["montage_configuration_snapshot_json"] = json.dumps(montage)
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    view = read_acquisition_signal_view(root)

    assert view.provenance["map_positions"]["F3"]["source"] == "manual"
    assert view.provenance["map_positions"]["F3"]["x"] == 0.2
    assert view.provenance["map_positions"]["F7"]["source"] == "template"
    assert view.provenance["map_positions"]["Cz"]["status"] == "available"
    assert view.provenance["map_positions"]["Cz"]["source"] == "template"


def test_record_without_alternate_catalogue_reads_default_but_rejects_switch(tmp_path):
    root = tmp_path / "recording"
    values, _ = fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    assert [profile["id"] for profile in recording.montage_catalogue] == ["saved-montage"]
    with service.open_access_session(recording, analysis_montage_id="saved-montage") as session:
        np.testing.assert_array_equal(session.read_samples(0, 10).values_v, values[:10, [1, 0]])
    with pytest.raises(WpfRecordingError, match="requested historical montage is not present"):
        read_acquisition_signal_view(root, "unsaved-average")


def test_output_colors_and_custom_order_do_not_remap_physical_sources(tmp_path):
    root = tmp_path / "recording"
    rows = [dict(row("F3", order=1), Color="#112233"),
            dict(row("F7", order=0), Color="#445566")]
    values, _ = fixture_recording(root, rows)
    original = (root / "samples-000001.bin").read_bytes()
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    derived = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    assert list(derived.channels) == ["F7-REF", "F3-REF"]
    with service.open_access_session(derived) as session:
        np.testing.assert_array_equal(session.read_samples(0, 200).values_v, values[:200, [1, 0]])
    assert (root / "samples-000001.bin").read_bytes() == original


@pytest.mark.parametrize("kind,negatives", [(1, ("F7",)), (2, ("F3", "F7", "Cz")), (3, ("F7", "Cz"))])
def test_formula_projects_all_reference_dependencies(tmp_path, kind, negatives):
    root = tmp_path / "recording"
    values, _ = fixture_recording(root, [row("F3", kind, negatives)])
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    derived = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    with service.open_access_session(derived) as session:
        indexes = [{"F3": 0, "F7": 1, "Cz": 2}[name] for name in negatives]
        block = session.read_samples(0, 200)
        np.testing.assert_allclose(block.values_v[:, 0], values[:200, 0] - values[:200, indexes].mean(axis=1), atol=0)
        assert block.values_v.dtype == np.float64


@pytest.mark.parametrize("damage", ["missing_snapshot", "swapped_mapping", "missing_negative", "unit", "kind", "duplicate", "mean_group", "device", "name"])
def test_unverifiable_snapshot_rejected_without_raw_fallback(tmp_path, damage):
    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    hardware = manifest["HardwareConfiguration"]
    montage = json.loads(hardware["montage_configuration_snapshot_json"])
    if damage == "missing_snapshot":
        del hardware["channel_configuration_snapshot_json"]
    elif damage == "swapped_mapping":
        montage["ChannelConfigurationSnapshot"]["Channels"][0]["NativeChannelIndex"] = 1
    elif damage == "missing_negative":
        montage["DerivedChannels"] = [row("F3", 1, ("M1",))]
    elif damage in {"unit", "kind"}:
        manifest["Channels"][0]["Unit" if damage == "unit" else "Kind"] = "uV" if damage == "unit" else "SampleCounter"
    elif damage == "duplicate":
        montage["DerivedChannels"] = [row("F3"), row("F3", order=1)]
    elif damage == "mean_group":
        montage["DerivedChannels"] = [row("F3", 2, ("F3", "F7"))]
    elif damage == "device":
        montage["ChannelConfigurationSnapshot"]["DeviceSignature"] = "another-layout"
    elif damage == "name":
        montage["DerivedChannels"][0]["Name"] = "F3-REF"
    hardware["montage_configuration_snapshot_json"] = json.dumps(montage)
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(WpfRecordingError, match="采集导联快照无法验证"):
        read_acquisition_signal_view(root)


def test_nan_source_propagates_to_derived_signal(tmp_path):
    from app.services.recordings.acquisition_analysis_signals import AcquisitionMontageSampleReader
    from app.services.recordings.recording_samples import ArraySampleReader
    root = tmp_path / "recording"
    fixture_recording(root, [row("F3", 3, ("F7", "Cz"))])
    reader = AcquisitionMontageSampleReader(ArraySampleReader(np.array([[1., np.nan, 2.], [3., 1., 1.]]), 200, ["F3", "F7", "Cz"]), read_acquisition_signal_view(root))
    assert np.isnan(reader.read(0, 2)[0, 0])
    assert reader.read(0, 2)[1, 0] == 2.


@pytest.mark.parametrize("analysis_type", ["spectrum", "spectrogram"])
def test_run_persists_signal_formula_and_accurate_reference(tmp_path, analysis_type):
    root = tmp_path / "recording"
    fixture_recording(root, [row("F3", 1, ("F7",))])
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    runs = RunService(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    run = runs.create(RunCreateRequest(recording_id=recording.id, analysis_type=analysis_type,
        config={"channels": ["F3-F7"], "time": {"start_s": 0, "end_s": 12}}))
    assert run.status == "completed", run.error
    assert run.reference["mode"] == "acquisition_montage_snapshot"
    source = run.channel_mapping["signal_source"]
    assert source["formulas"][0]["negative_labels"] == ["F7"]
    assert source["source_mapping"]["F3"]["native_channel_index"] == 0
    assert run.result_summary["analysis_reference"] == "acquisition_montage_snapshot"


@pytest.mark.parametrize("algorithm_id", ["psd", "stft", "rbp", "theta_beta", "iapf", "peak_frequency"])
@pytest.mark.parametrize("mode", ["static", "dynamic"])
def test_official_algorithms_use_registered_montage_signals(tmp_path, algorithm_id, mode):
    root = tmp_path / "recording"
    fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    runs = RunService(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    config = {
        "algorithm_id": algorithm_id, "mode": mode,
        "time": {"start_s": 0, "end_s": 12},
        "dynamic_window_s": 20 if algorithm_id in {"iapf", "theta_beta"} and mode == "dynamic" else 5,
        "refresh_step_s": 1,
    }
    if algorithm_id == "psd":
        config["channels"] = ["F3-REF"]
    else:
        config["channel"] = "F3-REF"
    run = runs.create(RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config=config))
    assert run.status in {"completed", "gate_failed"}, run.error
    assert run.channel_mapping["channels"] == ["F3-REF"]
    assert run.reference["mode"] == "acquisition_montage_snapshot"


def test_source_projection_enters_cache_identity(tmp_path):
    root = tmp_path / "recording"
    fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    runs = RunService(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    request = RunCreateRequest(recording_id=recording.id, config={
        "channels": ["F3-REF"], "time": {"start_s": 0, "end_s": 12}})
    resolved = runs._resolve_request(request, recording)
    source = service.analysis_signal_provenance(recording)
    service.analysis_signal_provenance = lambda _: {**source, "snapshot_sha256": "different-snapshot"}
    changed = runs._resolve_request(request, recording)
    assert changed["definition_sha256"] != resolved["definition_sha256"]


def test_analysis_signal_provenance_reuses_verified_snapshot_and_invalidates_on_manifest_change(tmp_path):
    root = tmp_path / "recording"
    fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    original = service._analysis_signal_provenance
    calls = 0

    def count_resolutions(value):
        nonlocal calls
        calls += 1
        return original(value)

    service._analysis_signal_provenance = count_resolutions
    first = service.analysis_signal_provenance(recording)
    first["source_mapping"].clear()
    assert service.analysis_signal_provenance(recording)["source_mapping"]
    assert calls == 1

    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["provenance_cache_test"] = True
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    service.analysis_signal_provenance(recording)
    assert calls == 2


def test_official_run_rejects_stale_historical_montage_identity(tmp_path):
    root = tmp_path / "recording"
    fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    runs = RunService(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    profile = recording.montage_catalogue[0]
    request = RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config={
        "algorithm_id": "peak_frequency", "channel": "F3-REF", "mode": "static",
        "time": {"start_s": 0, "end_s": 12}, "analysis_montage_id": profile["id"],
        "analysis_montage_revision": profile["revision"], "analysis_montage_fingerprint": "stale",
        "analysis_montage_outputs": [{"role": "F3", "output": "F3-REF", "unit": "V"}],
    })
    with pytest.raises(ValueError, match="ANALYSIS_MONTAGE_STALE"):
        runs._resolve_request(request, recording)


def test_official_run_rejects_valid_montage_with_wrong_role_mapping(tmp_path):
    root = tmp_path / "recording"
    fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    runs = RunService(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    profile = recording.montage_catalogue[0]
    request = RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config={
        "algorithm_id": "peak_frequency", "channel": "F3-REF", "mode": "static",
        "time": {"start_s": 0, "end_s": 12}, "analysis_montage_id": profile["id"],
        "analysis_montage_revision": profile["revision"], "analysis_montage_fingerprint": profile["fingerprint"],
        "analysis_montage_outputs": [{"role": "wrong-role", "output": "F3-REF", "unit": "V"}],
    })
    with pytest.raises(ValueError, match="ANALYSIS_MONTAGE_MAPPING_MISMATCH"):
        runs._resolve_request(request, recording)


@pytest.mark.parametrize("reference_kind, negatives", [(2, ("F3", "F7", "Cz")), (1, ("F7",))])
def test_historical_catalogue_projects_selected_profile_from_same_raw_channels(tmp_path, reference_kind, negatives):
    root = tmp_path / "recording"
    values, manifest = fixture_recording(root)
    hardware = manifest["HardwareConfiguration"]
    alternative = {
        "Id": "saved-average", "DeviceSignature": "ant-layout",
        "ChannelConfigurationSnapshot": json.loads(hardware["channel_configuration_snapshot_json"]),
        "AverageReferenceLabels": ["F3", "F7", "Cz"],
        "DerivedChannels": [row("F3", reference_kind, negatives, order=0)],
    }
    hardware["montage_catalogue_snapshot_json"] = json.dumps([
        json.loads(hardware["montage_configuration_snapshot_json"]), alternative,
    ])
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    source_paths = [root / "manifest.json", root / "samples-000001.bin"]
    source_checksums = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths}
    catalogue = historical_montage_catalogue(root)
    assert [item["id"] for item in catalogue] == ["saved-montage", "saved-average"]
    assert [item["is_acquisition_default"] for item in catalogue] == [True, False]
    assert historical_montage_catalogue(root, read_acquisition_signal_view(root)) == catalogue
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    assert recording.montage_catalogue == catalogue
    assert service.register_wpf_recording(str(root), signal_mode="acquisition_montage").montage_catalogue == catalogue
    assert service.require_recording(recording.id).montage_catalogue == catalogue
    restarted = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    assert restarted.require_recording(recording.id).montage_catalogue == catalogue
    with service.open_access_session(recording, analysis_montage_id="saved-average") as session:
        reference_indexes = [0, 1, 2] if reference_kind == 2 else [1]
        np.testing.assert_allclose(session.read_samples(0, 10).values_v[:, 0], values[:10, 0] - values[:10, reference_indexes].mean(axis=1))
    assert {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in source_paths} == source_checksums


def test_imported_recording_restores_montage_catalogue_and_projects_source_columns(tmp_path):
    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    hardware = manifest["HardwareConfiguration"]
    default = json.loads(hardware["montage_configuration_snapshot_json"])
    alternate = {**default, "Id": "saved-bipolar", "DerivedChannels": [row("F3", 1, ("F7",))]}
    channel_snapshot = json.loads(hardware["channel_configuration_snapshot_json"])
    channel_snapshot["Channels"] = [
        {**channel, "IsSelectedForDisplay": True} for channel in channel_snapshot["Channels"]
    ]
    recording = type("Imported", (), {
        "import_channel_configuration_snapshot_json": json.dumps(channel_snapshot),
        "import_channel_column_mapping_json": json.dumps([
            {"source_column": index, "native_channel_index": index} for index in range(3)]),
        "import_acquisition_montage_snapshot_json": None,
        "import_montage_configuration_snapshot_json": json.dumps(default),
        "import_montage_catalogue_snapshot_json": json.dumps([default, alternate]),
        "raw_channel_labels": ("F3", "F7", "Cz"),
        "channels": ("F3", "F7", "Cz"),
        "channel_types": ("eeg", "eeg", "eeg"),
    })()

    catalogue = imported_montage_catalogue(recording)
    assert [item["id"] for item in catalogue] == ["saved-montage", "saved-bipolar"]
    assert [item["is_acquisition_default"] for item in catalogue] == [True, False]
    view = read_imported_acquisition_signal_view(recording, "saved-bipolar")

    class Reader:
        names = ("F3", "F7", "Cz")
        sfreq = 200
        sample_count = 2400

        def read(self, start, stop, channels=None, check_cancelled=None):
            return np.column_stack((np.full(stop - start, 10e-6), np.full(stop - start, 3e-6)))

        def source_gaps(self, start, stop):
            return ()

        def close(self):
            pass

    projected = AcquisitionMontageSampleReader(Reader(), view)
    assert projected.names == ("F3-F7",)
    np.testing.assert_allclose(projected.read(0, 4)[:, 0], 7e-6)


def test_imported_montage_marks_outputs_unavailable_when_inputs_are_disabled(tmp_path):
    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    channel_snapshot = json.loads(manifest["HardwareConfiguration"]["channel_configuration_snapshot_json"])
    channel_snapshot["Channels"] = [
        {**channel, "IsSelectedForDisplay": channel["ElectrodeLabel"] != "F7"}
        for channel in channel_snapshot["Channels"]
    ]
    profile = json.loads(manifest["HardwareConfiguration"]["montage_configuration_snapshot_json"])
    profile["ChannelConfigurationSnapshot"] = channel_snapshot
    recording = type("Imported", (), {
        "import_channel_configuration_snapshot_json": json.dumps(channel_snapshot),
        "import_channel_column_mapping_json": json.dumps([
            {"source_column": index, "native_channel_index": index} for index in range(3)]),
        "import_acquisition_montage_snapshot_json": None,
        "import_montage_configuration_snapshot_json": json.dumps(profile),
        "import_montage_catalogue_snapshot_json": None,
        "raw_channel_labels": ("F3", "F7", "Cz"),
        "channels": ("F3", "F7", "Cz"),
        "channel_types": ("eeg", "eeg", "eeg"),
    })()

    catalogue = imported_montage_catalogue(recording)

    assert [item["available"] for item in catalogue[0]["outputs"]] == [False, True]
    assert catalogue[0]["outputs"][0]["unavailable_reason"] == "required_input_channel_disabled"
    assert catalogue[0]["available"] is True


def test_imported_montage_catalogue_resolves_base_profile_not_in_catalogue_and_marks_all_disabled(tmp_path):
    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    hardware = manifest["HardwareConfiguration"]
    base = json.loads(hardware["montage_configuration_snapshot_json"])
    alternate = {**base, "Id": "saved-bipolar", "DerivedChannels": [row("F3", 1, ("F7",))]}
    channel_snapshot = json.loads(hardware["channel_configuration_snapshot_json"])
    channel_snapshot["Channels"] = [
        {**channel, "IsSelectedForDisplay": channel["ElectrodeLabel"] != "F7"}
        for channel in channel_snapshot["Channels"]
    ]
    base["ChannelConfigurationSnapshot"] = channel_snapshot
    alternate["ChannelConfigurationSnapshot"] = channel_snapshot
    recording = type("Imported", (), {
        "import_channel_configuration_snapshot_json": json.dumps(channel_snapshot),
        "import_channel_column_mapping_json": json.dumps([
            {"source_column": index, "native_channel_index": index} for index in range(3)]),
        "import_acquisition_montage_snapshot_json": None,
        "import_montage_configuration_snapshot_json": json.dumps(base),
        # Catalogue intentionally omits base profile to verify fallback resolution.
        "import_montage_catalogue_snapshot_json": json.dumps([alternate]),
        "raw_channel_labels": ("F3", "F7", "Cz"),
        "channels": ("F3", "F7", "Cz"),
        "channel_types": ("eeg", "eeg", "eeg"),
    })()

    catalogue = imported_montage_catalogue(recording)

    assert [item["id"] for item in catalogue] == ["saved-montage", "saved-bipolar"]
    assert catalogue[0]["available"] is True
    assert catalogue[1]["available"] is False
    assert catalogue[1]["unavailable_reason"] == "required_input_channel_disabled"
    base_view = read_imported_acquisition_signal_view(recording, "saved-montage")
    assert base_view.provenance["montage_id"] == "saved-montage"


def test_imported_analysis_signals_imports_cleanly_before_acquisition_module():
    import subprocess
    import sys

    backend_dir = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "-c", "import app.services.recordings.imported_analysis_signals; import app.services.recordings.recordings"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_catalogue_hides_same_projection_written_under_different_ids(tmp_path):
    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    hardware = manifest["HardwareConfiguration"]
    default = json.loads(hardware["montage_configuration_snapshot_json"])
    default.update({"Name": "同一导联", "Revision": 1})
    legacy = {**default, "Id": "legacy-duplicate-id"}
    hardware["montage_configuration_snapshot_json"] = json.dumps(default)
    hardware["montage_catalogue_snapshot_json"] = json.dumps([default, legacy])
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(
        str(root), signal_mode="acquisition_montage", analysis_montage_profiles=[legacy],
    )

    assert len(recording.montage_catalogue) == 1
    assert recording.montage_catalogue[0]["id"] == default["Id"]
    assert service.require_recording(recording.id).montage_catalogue == recording.montage_catalogue


def compatible_average_profile(manifest):
    snapshot = json.loads(manifest["HardwareConfiguration"]["channel_configuration_snapshot_json"])
    return {
        "Id": "current-average-profile", "Name": "当前平均参考", "Revision": 3,
        "Fingerprint": "client-fingerprint-is-not-authoritative", "DeviceSignature": "ant-layout",
        "ChannelConfigurationSnapshot": snapshot,
        "AverageReferenceLabels": ["F3", "F7", "Cz"],
        "DerivedChannels": [row("F3", 2, ("F3", "F7", "Cz"), order=0)],
    }


def test_explicit_compatible_profile_is_persisted_resolved_and_keeps_raw_immutable(tmp_path):
    root = tmp_path / "recording"
    values, manifest = fixture_recording(root)
    profile = compatible_average_profile(manifest)
    raw_paths = [root / "manifest.json", root / "samples-000001.bin"]
    original_checksums = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in raw_paths}
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")

    recording = service.register_wpf_recording(
        str(root), signal_mode="acquisition_montage", analysis_montage_profiles=[profile],
    )
    snapshots = [item for item in recording.montage_catalogue if item.get("snapshot_source") == "analysis_configuration_snapshot"]
    snapshot = snapshots[0]
    assert snapshot["id"].startswith("analysis-montage-")
    assert snapshot["id"] != profile["Id"]
    assert snapshot["source_profile_id"] == profile["Id"]
    assert snapshot["fingerprint"] == snapshot["id"].removeprefix("analysis-montage-")
    assert snapshot["revision"] == "3"

    selected = service.select_analysis_montage(recording, snapshot["id"])
    assert selected.channels == ("F3-AVG",)
    with service.open_access_session(selected) as session:
        expected = values[:20, 0] - values[:20, :3].mean(axis=1)
        np.testing.assert_allclose(session.read_samples(0, 20).values_v[:, 0], expected, rtol=0, atol=1e-18)

    reloaded = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    persisted = reloaded.require_recording(recording.id)
    assert next(item for item in persisted.montage_catalogue if item["id"] == snapshot["id"]) == snapshot
    assert {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in raw_paths} == original_checksums


def test_official_run_uses_explicit_analysis_snapshot_channels_and_provenance(tmp_path):
    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    profile = compatible_average_profile(manifest)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = service.register_wpf_recording(
        str(root), signal_mode="acquisition_montage", analysis_montage_profiles=[profile],
    )
    selected = next(item for item in recording.montage_catalogue if item.get("snapshot_source") == "analysis_configuration_snapshot")
    runs = RunService(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    request = RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config={
        "algorithm_id": "peak_frequency", "channel": "F3-AVG", "mode": "static",
        "time": {"start_s": 0, "end_s": 12}, "analysis_montage_id": selected["id"],
        "analysis_montage_revision": selected["revision"], "analysis_montage_fingerprint": selected["fingerprint"],
        "analysis_montage_outputs": [{"role": "F3", "output": "F3-AVG", "unit": "V"}],
    })

    run = runs.create(request)
    assert run.status in {"completed", "gate_failed"}, run.error
    assert run.channel_mapping["channels"] == ["F3-AVG"]
    assert run.channel_mapping["analysis_montage"]["id"] == selected["id"]
    source = run.channel_mapping["signal_source"]
    assert source["snapshot_source"] == "analysis_configuration_snapshot"
    assert source["source_profile_id"] == profile["Id"]
    assert source["montage_id"] == selected["id"]


def test_queued_official_run_resolves_selected_montage_before_channel_validation(tmp_path):
    from app.services.analysis.runs.run_queue import PersistentRunQueue

    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    profile = compatible_average_profile(manifest)
    recordings = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    recording = recordings.register_wpf_recording(
        str(root), signal_mode="acquisition_montage", analysis_montage_profiles=[profile],
    )
    snapshot = next(
        item for item in recording.montage_catalogue
        if item.get("snapshot_source") == "analysis_configuration_snapshot"
    )
    queue = PersistentRunQueue(recordings, recordings.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    request = RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config={
        "algorithm_id": "peak_frequency", "channel": "F3-AVG", "mode": "static",
        "time": {"start_s": 0, "end_s": 12}, "analysis_montage_id": snapshot["id"],
        "analysis_montage_revision": snapshot["revision"],
        "analysis_montage_fingerprint": snapshot["fingerprint"],
        "analysis_montage_outputs": [{"role": "F3", "output": "F3-AVG", "unit": "V"}],
    })

    queued = queue.enqueue(request)
    assert queued.channel_mapping["channels"] == ["F3-AVG"]
    result = queue.process_next()
    assert result is not None
    assert result.status in {"completed", "gate_failed"}, result.error
    assert result.channel_mapping["analysis_montage"]["id"] == snapshot["id"]


def test_first_registration_api_returns_complete_montage_catalogue(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    root = tmp_path / "recording"
    _, manifest = fixture_recording(root)
    hardware = manifest["HardwareConfiguration"]
    default = json.loads(hardware["montage_configuration_snapshot_json"])
    alternative = {**default, "Id": "saved-bipolar", "DerivedChannels": [row("F3", 1, ("F7",))]}
    hardware["montage_catalogue_snapshot_json"] = json.dumps([default, alternative])
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    monkeypatch.setattr(app.state, "recording_service", service)
    monkeypatch.setattr(app.state.audit_service, "record", lambda *args, **kwargs: None)
    client = TestClient(app)
    payload = {"source_directory": str(root), "signal_mode": "acquisition_montage"}
    first = client.post("/api/recordings/register-wpf", json=payload)
    assert first.status_code == 201
    catalogue = first.json()["montage_catalogue"]
    assert [profile["id"] for profile in catalogue] == ["saved-montage", "saved-bipolar"]
    assert catalogue[1]["outputs"][0]["id"] == "F3-F7"
    assert client.post("/api/recordings/register-wpf", json=payload).json()["montage_catalogue"] == catalogue
    assert client.get(f"/api/recordings/{first.json()['id']}").json()["montage_catalogue"] == catalogue


def test_brainbeat_hardware_reference_roles_are_not_guessed_from_bipolar_names():
    from app.algorithms.brainbeat.config import BrainbeatConfig
    BrainbeatConfig(channel="Fz-REF", secondary_channel="Pz-REF", mode="static", start_s=0, end_s=10)
    with pytest.raises(ValueError):
        BrainbeatConfig(channel="Fz-Pz", secondary_channel="Pz-REF", mode="static", start_s=0, end_s=10)


def test_ref_spectrum_matches_the_same_historical_raw_signal(tmp_path):
    root = tmp_path / "recording"
    fixture_recording(root)
    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    raw = service.register_wpf_recording(str(root))
    derived = service.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
    from app.services.analysis.spectral_analysis import SpectralAnalysisService
    spectral = SpectralAnalysisService(service, OfflineScientificPreprocessingService.for_recordings(service))
    raw_psd = spectral.load_spectrum(raw, 0, 12, ["F3"])
    derived_psd = spectral.load_spectrum(derived, 0, 12, ["F3-REF"])
    assert raw_psd["frequencies_hz"] == derived_psd["frequencies_hz"]
    np.testing.assert_allclose(raw_psd["psd"]["F3"], derived_psd["psd"]["F3-REF"], rtol=1e-12, atol=0)
