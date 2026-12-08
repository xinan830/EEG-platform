import hashlib
import json
from pathlib import Path

import numpy as np
import pyedflib
import pytest

from app.models.artifact_references import ChannelIdentitySelection, ChannelIdentityUpdate
from app.models.sleep_staging import SleepStagingRequest
from app.scientific.primitives.sleep_staging import RawEnginePrediction
from app.services.analysis.sleep_staging_service import SleepStagingService
from app.services.recordings.recording_channel_roles import resolve_recording_roles, save_recording_identities
from app.services.recordings.recording_import import EdfBdfImportService, StagedRecordingImport
from app.services.recordings.recordings import RecordingService


@pytest.mark.parametrize(
    ("suffix", "filetype", "digital_limits"),
    [(".edf", pyedflib.FILETYPE_EDFPLUS, (-32768, 32767)),
     (".bdf", pyedflib.FILETYPE_BDFPLUS, (-8388608, 8388607))],
)
def test_imported_psg_roles_and_low_amplitude_advisory(tmp_path: Path, suffix, filetype, digital_limits):
    labels = ["EEG C4-A1", "EOG horizontal", "EMG submental", "EMG leg", "ECG Lead I", "Fp1"]
    fs, seconds = 100, 301
    t = np.arange(fs * seconds) / fs
    eeg = 2 * np.sin(2 * np.pi * 2 * t)
    eeg[-fs:] *= 30
    signals_uv = [eeg, 16 * np.sin(2 * np.pi * t), 0.1 * np.sin(2 * np.pi * 15 * t),
                  np.zeros_like(t), np.zeros_like(t), np.zeros_like(t)]
    source = tmp_path / f"psg{suffix}"
    with pyedflib.EdfWriter(str(source), len(labels), filetype) as writer:
        writer.setSignalHeaders([
            dict(label=name, dimension="uV", sample_frequency=fs, physical_min=-100, physical_max=100,
                 digital_min=digital_limits[0], digital_max=digital_limits[1], transducer="", prefilter="")
            for name in labels
        ])
        writer.writeSamples(signals_uv)

    recordings = RecordingService(tmp_path / "recordings", tmp_path / "db.sqlite3")
    rec = recordings.create_imported_recording(source.name, suffix, source.read_bytes())
    assert list(rec.raw_channel_labels) == list(rec.channels) == labels
    roles = resolve_recording_roles(recordings.storage_dir, rec)
    assert [(r.identity.primary_type, r.identity.site) for r in roles] == [
        ("eeg", None), ("dedicated_eog", None), ("emg", "chin"),
        ("emg", None), ("ecg", None), ("eeg", None),
    ]

    def runner(raw, eeg_name, eog_name, emg_name, *_):
        assert (eeg_name, eog_name, emg_name) == tuple(labels[:3])
        assert raw.n_times == fs * 300
        np.testing.assert_allclose(raw.get_data().T * 1e6, np.array(signals_uv[:3]).T[:raw.n_times], atol=0.004)
        return RawEnginePrediction(["N3"] * 10, [dict(W=0, N1=0, N2=0, N3=1, R=0)] * 10)

    service = SleepStagingService(recordings, engine_runner=runner)
    options = service.get_options(rec.id)
    assert [ch.name for ch in options.eeg_channels] == [labels[0], labels[5]]
    assert [ch.name for ch in options.eog_channels] == [labels[1]]
    assert [ch.name for ch in options.emg_channels] == [labels[2]]
    result = service.compute_sleep_staging(rec.id, SleepStagingRequest())
    assert result.provenance.modality_mode == "eeg_eog_emg"
    assert all(epoch.stage == "N3" and epoch.confidence == 1 for epoch in result.epochs)
    assert len(result.provenance.warnings) == 1
    assert "EEG（EEG C4-A1）：1.41 µV" in result.provenance.warnings[0]
    assert "EOG" not in result.provenance.warnings[0]
    assert "EMG" not in result.provenance.warnings[0]

    save_recording_identities(
        recordings, rec, ChannelIdentityUpdate(
            source_sha256=rec.source_sha256,
            channels=[ChannelIdentitySelection(name=labels[2], primary_type="emg")],
        ),
    )
    assert service.get_options(rec.id).emg_channels == []

    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    analog_columns = [
        {"NativeChannelIndex": i, "ExpectedKind": 2, "ElectrodeLabel": label,
         "IsSelectedForDisplay": True, "DisplayOrder": i}
        for i, label in enumerate(labels)
    ]
    snapshot = {
        "exported_signal_sha256": digest,
        "channel_configuration_snapshot_json": {"Channels": analog_columns},
        "channels": [
            {"export_label": label, "source_label": label, "native_channel_index": i, "kind": "2",
             **({"physiological_identity": {"primary_type": "emg", "site": None}} if i == 2 else {})}
            for i, label in enumerate(labels)
        ],
    }
    roundtrip = EdfBdfImportService(recordings).publish_standalone(
        StagedRecordingImport(source, source.name, suffix, digest, source.stat().st_size),
        export_channel_identity_json=json.dumps(snapshot),
    )
    assert len(json.loads(roundtrip.import_channel_column_mapping_json)) == len(labels)
    opts = service.get_options(roundtrip.id)
    assert [ch.name for ch in opts.eog_channels] == [labels[1]]
    assert opts.emg_channels == []
