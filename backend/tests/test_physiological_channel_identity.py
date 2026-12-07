"""Comprehensive tests for canonical physiological channel identity, snapshots, resolver, ICA, and cache invalidation."""
from __future__ import annotations

import json
import struct
from threading import Event

import mne
import numpy as np
import pytest

from app.models.artifact_references import ChannelIdentitySelection, ChannelIdentityUpdate
from app.models.run import RunCreateRequest, RunStatus
from app.bootstrap import build_builtin_registry
from app.scientific.contracts.artifact_removal import ArtifactRemovalSpec
from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
from app.services.analysis.runs.run_queue import PersistentRunQueue
from app.services.preprocessing.artifact_inspection import inspect_recording_ica_components
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.physiological_channel_identity import (
    parse_physiological_identity,
    validate_wpf_identity_snapshot,
)
from app.services.recordings.recording_channel_roles import (
    discover_artifact_references,
    resolve_recording_roles,
    resolve_removal_references,
    role_fingerprint,
    save_recording_identities,
    scientific_channel_names,
)
from app.services.recordings.recording_geometry import recording_electrode_geometry
from app.services.recordings.recordings import RecordingService
from app.services.viewer.recording_signal_export import RecordingSignalExporter


def _make_wpf_with_snapshot(
    tmp_path,
    *,
    snapshot_channels: list[dict] | None = None,
    include_snapshot: bool = True,
    with_trigger: bool = True,
    with_geometry: bool = False,
):
    root = tmp_path / "wpf-source"
    root.mkdir(parents=True)
    rate, count = 250, 4000
    t = np.arange(count) / rate
    rng = np.random.default_rng(7)
    eye = sum(110e-6 * np.exp(-0.5 * ((t - c) / 0.08) ** 2) for c in (2, 5, 8, 11, 14))
    eeg = rng.normal(0, 3e-6, (count, 4)) + 8e-6 * np.sin(2 * np.pi * t[:, None] * [8, 10, 12, 18])
    eeg[:, 0] += eye
    eeg[:, 1] += 0.6 * eye
    aux_eog = eye
    aux_emg = rng.normal(0, 5e-6, count)

    cols = [eeg, aux_eog, aux_emg]
    manifest_channels = [
        {"StreamIndex": 0, "NativeChannelIndex": 0, "Label": "Fp1", "Kind": "Reference", "Unit": "V"},
        {"StreamIndex": 1, "NativeChannelIndex": 1, "Label": "F3", "Kind": "Reference", "Unit": "V"},
        {"StreamIndex": 2, "NativeChannelIndex": 2, "Label": "C3", "Kind": "Reference", "Unit": "V"},
        {"StreamIndex": 3, "NativeChannelIndex": 3, "Label": "O1", "Kind": "Reference", "Unit": "V"},
        {"StreamIndex": 4, "NativeChannelIndex": 4, "Label": "EOG_L", "Kind": "Bipolar", "Unit": "V"},
        {"StreamIndex": 5, "NativeChannelIndex": 5, "Label": "EMG_Chin", "Kind": "Bipolar", "Unit": "V"},
    ]
    if with_trigger:
        cols.append(np.zeros(count))
        manifest_channels.append({"StreamIndex": 6, "NativeChannelIndex": 6, "Label": "Trigger", "Kind": "Trigger", "Unit": "V"})
        counter_idx = 7
    else:
        counter_idx = 6
    cols.append(np.arange(count))
    manifest_channels.append({"StreamIndex": counter_idx, "NativeChannelIndex": counter_idx, "Label": "Counter", "Kind": "SampleCounter", "Unit": "count"})

    values = np.column_stack(cols)
    if snapshot_channels is None:
        snapshot_channels = [
            {"NativeChannelIndex": 0, "ExpectedKind": 1, "ElectrodeLabel": "Fp1", "IsSelectedForDisplay": True, "DisplayOrder": 0,
             "PhysiologicalIdentity": {"PrimaryType": "eeg", "SecondaryUses": ["eog_proxy"]}},
            {"NativeChannelIndex": 1, "ExpectedKind": 1, "ElectrodeLabel": "F3", "IsSelectedForDisplay": True, "DisplayOrder": 1},
            {"NativeChannelIndex": 2, "ExpectedKind": 1, "ElectrodeLabel": "C3", "IsSelectedForDisplay": True, "DisplayOrder": 2},
            {"NativeChannelIndex": 3, "ExpectedKind": 1, "ElectrodeLabel": "O1", "IsSelectedForDisplay": True, "DisplayOrder": 3},
            {"NativeChannelIndex": 4, "ExpectedKind": 2, "ElectrodeLabel": "EOG_L", "IsSelectedForDisplay": True, "DisplayOrder": 4,
             "PhysiologicalIdentity": {"PrimaryType": "dedicated_eog", "Site": "left_eye", "SecondaryUses": []}},
            {"NativeChannelIndex": 5, "ExpectedKind": 2, "ElectrodeLabel": "EMG_Chin", "IsSelectedForDisplay": True, "DisplayOrder": 5,
             "PhysiologicalIdentity": {"PrimaryType": "emg", "Site": "chin", "SecondaryUses": []}},
        ]

    snapshot: dict = {"Id": "cap-1", "DeviceSignature": "sig-1", "Channels": snapshot_channels}
    if with_geometry:
        sites = mne.channels.make_standard_montage("colin27_1020").get_positions()["ch_pos"]
        snapshot["ElectrodeGeometry"] = {
            "schema_version": "recording-electrode-geometry-v1",
            "coordinate_unit": "m",
            "coordinate_frame": "head",
            "source_id": "mne.colin27_1020",
            "source_kind": "standard_template",
            "source_sha256": "a" * 64,
            "coordinate_transform": "template",
            "electrodes": [
                {"label": lbl, "native_channel_index": idx, "position_m": sites[lbl].tolist()}
                for idx, lbl in enumerate(("Fp1", "F3", "C3", "O1"))
            ],
        }

    manifest = {
        "SessionId": "phys-session",
        "RecordingStartUtc": "2026-12-07T00:00:00+00:00",
        "SamplingRateHz": rate,
        "EegSignalUnit": "V",
        "Channels": manifest_channels,
        "HardwareConfiguration": ({"channel_configuration_snapshot_json": json.dumps(snapshot)} if include_snapshot else {}),
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "recording-summary.json").write_text(json.dumps({"status": "completed"}), encoding="utf-8")
    with (root / "samples-000001.bin").open("wb") as stream:
        stream.write(struct.pack("<qiiq", 0, count, values.shape[1], 0))
        values.astype("<f8").tofile(stream)

    service = RecordingService(tmp_path / "stored", tmp_path / "db.sqlite3")
    return service, root, values


def test_parse_physiological_identity_rejects_incompatible_combinations():
    assert parse_physiological_identity({"primary_type": "eeg", "secondary_uses": ["eog_proxy"]}).is_eog_proxy
    assert parse_physiological_identity({"primary_type": "dedicated_eog", "site": "left_eye"}).site == "left_eye"
    assert parse_physiological_identity({"primary_type": "emg", "site": "limb_right"}).site == "limb_right"
    assert parse_physiological_identity("eog").primary_type == "dedicated_eog"

    for bad in (
        {"primary_type": "dedicated_eog", "secondary_uses": ["eog_proxy"]},
        {"primary_type": "ecg", "site": "chin"},
        {"primary_type": "eeg", "site": "left_eye"},
        {"primary_type": "emg", "site": "left_eye"},
        {"primary_type": "emg", "secondary_uses": ["eog_proxy"]},
        {"primary_type": "unknown_type"},
    ):
        with pytest.raises(ValueError, match="CHANNEL_IDENTITY_INVALID"):
            parse_physiological_identity(bad, channel_name="Ch1")


def test_wpf_snapshot_validation_ignores_trigger_and_rejects_mismatches(tmp_path):
    service, root, _ = _make_wpf_with_snapshot(tmp_path, with_trigger=True)
    recording = service.register_wpf_recording(str(root))
    roles = resolve_recording_roles(service.storage_dir, recording)
    assert [(r.name, r.identity.primary_type, r.identity.site, r.identity.secondary_uses, r.identity_source) for r in roles] == [
        ("Fp1", "eeg", None, ("eog_proxy",), "acquisition_snapshot"),
        ("F3", "eeg", None, (), "acquisition_snapshot"),
        ("C3", "eeg", None, (), "acquisition_snapshot"),
        ("O1", "eeg", None, (), "acquisition_snapshot"),
        ("EOG_L", "dedicated_eog", "left_eye", (), "acquisition_snapshot"),
        ("EMG_Chin", "emg", "chin", (), "acquisition_snapshot"),
    ]
    assert scientific_channel_names(service, recording) == ("Fp1", "F3", "C3", "O1")

    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    # Trigger channel with V unit cannot be added to snapshot.
    bad_snap = json.loads(manifest["HardwareConfiguration"]["channel_configuration_snapshot_json"])
    bad_snap["Channels"].append({"NativeChannelIndex": 6, "ExpectedKind": 3, "ElectrodeLabel": "Trigger", "IsSelectedForDisplay": False, "DisplayOrder": 6})
    manifest["HardwareConfiguration"]["channel_configuration_snapshot_json"] = json.dumps(bad_snap)
    with pytest.raises(ValueError, match="CHANNEL_IDENTITY_MISMATCH"):
        validate_wpf_identity_snapshot(manifest)


def test_legacy_v1_sidecar_reads_as_dedicated_eog_without_rewriting_file(tmp_path):
    service, root, _ = _make_wpf_with_snapshot(tmp_path)
    recording = service.register_wpf_recording(str(root))
    from app.services.recordings.recording_channel_roles import identity_path
    sidecar = identity_path(service.storage_dir, recording)
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    raw_v1 = json.dumps({"schema_version": "recording-channel-identities-v1", "source_sha256": recording.source_sha256, "channels": [{"name": "F3", "identity": "eog"}]})
    sidecar.write_text(raw_v1, encoding="utf-8")

    roles = {r.name: r for r in resolve_recording_roles(service.storage_dir, recording)}
    assert roles["F3"].identity.primary_type == "dedicated_eog"
    assert roles["F3"].identity.is_eog_proxy is False
    assert sidecar.read_text(encoding="utf-8") == raw_v1


def test_eog_proxy_only_change_invalidates_caches_and_runs_while_keeping_eeg_channel(tmp_path):
    service, root, _ = _make_wpf_with_snapshot(tmp_path, with_geometry=True)
    recording = service.register_wpf_recording(str(root))
    offline_prep = OfflineScientificPreprocessingService.for_recordings(service)
    before_fp = role_fingerprint(service.storage_dir, recording)
    before_prep = offline_prep.prepare_continuous(recording, low_hz=1, high_hz=45, notch_hz=50)
    queue = PersistentRunQueue(service, service.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    queued = queue.enqueue(RunCreateRequest(recording_id=recording.id, analysis_type="spectrum", config={"channels": ["Fp1", "F3"], "time": {"start_s": 0, "end_s": 10}}))

    # Remove eog_proxy from Fp1 -> recording stays EEG, but fingerprint & caches invalidate.
    save_recording_identities(service, recording, ChannelIdentityUpdate(
        source_sha256=recording.source_sha256,
        channels=[ChannelIdentitySelection(name="Fp1", source_column=0, primary_type="eeg", secondary_uses=[])],
    ))
    updated = service.require_recording(recording.id)
    assert role_fingerprint(service.storage_dir, updated) != before_fp
    assert scientific_channel_names(service, updated) == ("Fp1", "F3", "C3", "O1")
    assert offline_prep.prepare_continuous(updated, low_hz=1, high_hz=45, notch_hz=50) is not before_prep
    assert queue.process_next().status is RunStatus.FAILED
    assert queue.list_artifacts(queued.run_id) == []


def test_ica_eog_reference_precedence_and_proxy_retention(tmp_path):
    service, root, _ = _make_wpf_with_snapshot(tmp_path)
    recording = service.register_wpf_recording(str(root))
    # Snapshot has dedicated EOG_L AND Fp1 eog_proxy -> dedicated_eog wins over proxy.
    spec = resolve_removal_references(service, recording, ArtifactRemovalSpec(method="ica_infomax", ica_n_components=3))
    assert spec.eog_channels == ("EOG_L",)
    assert spec.eog_channel_source == "dedicated_eog"

    # Reassign EOG_L to unconfirmed -> configured eog_proxy (Fp1) takes precedence without allow_frontal_eog_proxy!
    save_recording_identities(service, recording, ChannelIdentityUpdate(
        source_sha256=recording.source_sha256,
        channels=[ChannelIdentitySelection(name="EOG_L", source_column=4, primary_type="unconfirmed")],
    ))
    updated = service.require_recording(recording.id)
    report = inspect_recording_ica_components(service, updated, removal_spec=ArtifactRemovalSpec(method="ica_infomax", ica_n_components=3))
    assert report["eog_channels_used"] == ["Fp1"]
    assert report["eog_channel_source"] == "configured_eog_proxy"
    assert "Fp1" in report["channels"]
    assert "Trigger" not in report["channels"]
    with pytest.raises(ValueError, match="EOG 回归只接受专用 EOG"):
        OfflineScientificPreprocessingService.for_recordings(service).prepare_continuous(
            updated,
            low_hz=1,
            high_hz=45,
            notch_hz=50,
            artifact_removal_spec=ArtifactRemovalSpec(method="eog_regression", eog_channels=("Fp1",)),
        )


def test_dedicated_aux_excluded_from_spherical_geometry_and_role_resolver_works(tmp_path):
    service, root, _ = _make_wpf_with_snapshot(tmp_path, with_geometry=True)
    recording = service.register_wpf_recording(str(root))
    # Mark F3 as dedicated EMG -> excluded from geometry even though snapshot had F3 electrode!
    save_recording_identities(service, recording, ChannelIdentityUpdate(
        source_sha256=recording.source_sha256,
        channels=[ChannelIdentitySelection(name="F3", source_column=1, primary_type="emg", site="limb_left")],
    ))
    updated = service.require_recording(recording.id)
    geom = recording_electrode_geometry(updated, storage_dir=service.storage_dir)
    assert [row["label"] for row in geom["electrodes"]] == ["Fp1", "C3", "O1"]

    ctx = _RecordingAlgorithmContext(service, updated)
    resolved = ctx.resolve_physiological_roles(("eeg", "eog_left", "emg_chin", "limb_left_emg"))
    assert resolved["eeg"].channel_names == ("Fp1", "C3", "O1")
    assert resolved["eog_left"].channel_names == ("EOG_L",)
    assert resolved["emg_chin"].channel_names == ("EMG_Chin",)
    assert resolved["limb_left_emg"].channel_names == ("F3",)
    with pytest.raises(ValueError, match="PHYSIOLOGICAL_ROLE_UNAVAILABLE"):
        ctx.resolve_physiological_roles(("ecg",))
    ctx.close()


@pytest.mark.parametrize("fmt", ["edf", "bdf"])
def test_edf_bdf_export_reimport_preserves_emg_site_and_eog_proxy(tmp_path, fmt):
    service, root, _ = _make_wpf_with_snapshot(tmp_path)
    recording = service.register_wpf_recording(str(root))
    package = RecordingSignalExporter(tmp_path / "export").export(recording, fmt, Event())
    try:
        signal = package.directory / f"recording.{fmt}"
        sidecar = json.loads(signal.with_suffix(signal.suffix + ".labels.json").read_text(encoding="utf-8"))
        identity = {
            "exported_signal_sha256": sidecar["exported_signal_sha256"],
            "channel_configuration_snapshot_json": sidecar["hardware"]["channel_configuration_snapshot_json"],
            "channels": sidecar["channels"],
            "hardware": sidecar["hardware"],
        }
        from test_recording_import import _client
        client, imported_service, _ = _client(tmp_path / "imported")
        res = client.post("/api/recordings/import", files={"file": (signal.name, signal.read_bytes())}, data={"export_channel_identity_json": json.dumps(identity)})
        assert res.status_code == 201, res.text
        imported = imported_service.require_recording(res.json()["id"])
        cat = discover_artifact_references(imported_service, imported)
        assert [(c["name"], c["primary_type"], c["site"], c["secondary_uses"]) for c in cat["channels"]] == [
            ("Fp1", "eeg", None, ["eog_proxy"]),
            ("F3", "eeg", None, []),
            ("C3", "eeg", None, []),
            ("O1", "eeg", None, []),
            ("EOG_L", "dedicated_eog", "left_eye", []),
            ("EMG_Chin", "emg", "chin", []),
            ("Trigger", "unconfirmed", None, []),
        ]
    finally:
        package.close()


def test_legacy_wpf_without_snapshot_and_native_edf_emg_metadata(tmp_path):
    # 1. Legacy WPF without channel_configuration_snapshot_json registers and preserves manifest unchanged after correction.
    service, root, _ = _make_wpf_with_snapshot(tmp_path / "legacy-wpf", include_snapshot=False)
    manifest_bytes_before = (root / "manifest.json").read_bytes()
    recording = service.register_wpf_recording(str(root))
    save_recording_identities(service, recording, ChannelIdentityUpdate(
        source_sha256=recording.source_sha256,
        channels=[ChannelIdentitySelection(name="EOG_L", primary_type="dedicated_eog", site="left_eye")],
    ))
    assert (root / "manifest.json").read_bytes() == manifest_bytes_before

    # 2. Imported EDF metadata with native EMG channel_type preserves primary_type='emg', site=None, excluded from EEG.
    from dataclasses import replace as dc_replace
    from app.models.recording import RecordingSummary
    imported_emg = RecordingSummary(
        id="edf-emg-1",
        original_name="native_emg.edf",
        stored_name="edf-emg-1.edf",
        extension=".edf",
        created_at="2026-12-07T00:00:00+00:00",
        sfreq=250.0,
        duration_s=2.0,
        channels=("Fp1", "F3", "EMG1"),
        raw_channel_labels=("Fp1", "F3", "EMG1"),
        channel_types=("eeg", "eeg", "emg"),
        channel_units=("uV", "uV", "uV"),
        source_sha256="b" * 64,
    )
    roles = resolve_recording_roles(None, imported_emg)
    assert roles[2].identity.primary_type == "emg"
    assert roles[2].identity.site is None
    assert roles[2].name not in scientific_channel_names(None, imported_emg)
    confirmed = dc_replace(imported_emg, channel_identities=((2, "EMG1", "emg", "chin", ()),))
    assert resolve_recording_roles(None, confirmed)[2].identity.site == "chin"
