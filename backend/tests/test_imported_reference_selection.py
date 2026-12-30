"""A source-column mapping does not imply a common acquisition reference."""
import json
from dataclasses import replace

import pytest

from app.models.recording import RecordingSummary
from app.services.recordings.imported_analysis_signals import (
    enrich_imported_recording_summary, read_imported_acquisition_signal_view,
)
from app.services.recordings.recording_import_bindings import _bind_import_rows


def _preview(raw=("EEG F3", "ECG", "EEG F4")):
    names = ("F3", "ECG", "F4")
    kinds = ["eeg", "ecg", "eeg"]
    rows = [dict(RawLabel=label, DisplayName=name, ScientificLabel=name,
                 Role=kind, ShowInReview=i != 2)
            for i, (label, name, kind) in enumerate(zip(raw, names, kinds))]
    units = ("uV",) * len(raw)
    snapshot, mapping = _bind_import_rows(rows, raw, kinds, units)
    return RecordingSummary("sample", "sample.edf", "stored.edf", ".edf", "",
        channels=names, raw_channel_labels=raw, channel_types=tuple(kinds), channel_units=units,
        source_sha256="a" * 64, import_channel_configuration_snapshot_json=snapshot,
        import_channel_column_mapping_json=mapping)


def test_service_requires_current_receipt_for_original_and_derived_inputs(tmp_path):
    from app.services.recordings.recordings import RecordingService
    from app.services.recordings.recording_input_state import confirm_shared_reference, revoke_shared_reference
    from app.api.recordings import _serialize
    from app.persistence import connect_database
    from app.persistence.repositories.recording import RecordingRepository

    svc = RecordingService(tmp_path / "signals", tmp_path / "data.sqlite3")
    with connect_database(svc.database_path) as db:
        RecordingRepository.insert_with_metadata(db, _preview())
    rec = svc.require_recording("sample")
    candidate = rec.montage_catalogue[0]["id"]
    with pytest.raises(ValueError):
        svc.select_analysis_montage(rec, candidate)
    state = confirm_shared_reference(svc, rec.id)
    from app.services.recordings.shared_reference_sessions import SharedReferenceError
    with pytest.raises(SharedReferenceError) as conflict:
        confirm_shared_reference(svc, rec.id)
    assert conflict.value.code == "SHARED_REFERENCE_ALREADY_CONFIRMED"
    fresh = svc.require_recording(rec.id)
    assert _serialize(fresh)["montage_catalogue"][0]["id"] == candidate
    choices = state["montage_catalogue"] + [x for x in state["derived_options"] if x["available"]]
    assert len(choices) >= 2
    for item in choices:
        selected = svc.select_analysis_montage(fresh, item["id"])
        assert selected.channels == tuple(x["id"] for x in item["outputs"])
    revoke_shared_reference(svc, rec.id, confirmation_id=state["confirmation"]["confirmation_id"])
    for item in choices:
        with pytest.raises(ValueError):
            svc.select_analysis_montage(fresh, item["id"])
    again = confirm_shared_reference(svc, rec.id)
    assert again["confirmation"]["confirmation_id"] != state["confirmation"]["confirmation_id"]
    with pytest.raises(ValueError):
        svc.select_analysis_montage(fresh, choices[0]["id"])

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.recording_input_selection import router
    app = FastAPI()
    app.include_router(router)
    app.state.recording_service = svc
    with TestClient(app) as client:
        preview = client.get("/api/recordings/sample/input-state").json()
        assert preview["active_confirmation"] is None
        assert preview["montage_catalogue"][0]["id"] == candidate
        assert not any(item["available"] for item in preview["derived_options"])
        endpoint = "/api/recordings/sample/shared-reference/confirm"
        assert client.delete(endpoint).status_code == 422
        assert client.delete(endpoint, params={"confirmation_id": again["confirmation"]["confirmation_id"]}).is_success
        confirmed = client.post(endpoint, json={"expected_source_sha256": rec.source_sha256}).json()
        assert confirmed["montage_catalogue"][0]["id"] != candidate
        assert confirmed["confirmation"]["confirmation_id"]


def test_original_selection_is_explicit_bound_to_input_and_reversible():
    original = _preview()
    snapshot = json.loads(original.import_channel_configuration_snapshot_json)
    assert [ch["ExpectedKind"] for ch in snapshot["Channels"]] == [1, 1]
    for ch in snapshot["Channels"]:
        ch["ExpectedKind"] = 2
    legacy = replace(original, import_channel_configuration_snapshot_json=json.dumps(snapshot))
    rec = enrich_imported_recording_summary(legacy)
    assert rec.selected_montage_id is None and rec.analysis_channels == ("F3", "F4")
    assert rec.montage_catalogue == enrich_imported_recording_summary(original).montage_catalogue
    option, = rec.montage_catalogue
    assert not option["is_acquisition_default"] and option["hardware_reference"] is None
    assert option["snapshot_source"] == "import_user_confirmation"
    with pytest.raises(ValueError):
        read_imported_acquisition_signal_view(rec)
    view = read_imported_acquisition_signal_view(rec, option["id"])
    assert [(s.positive, s.negatives) for s in view.signals] == [("F3", ()), ("F4", ())]
    assert view.provenance["source_mapping"]["F4"]["stream_index"] == 2
    with pytest.raises(ValueError):
        read_imported_acquisition_signal_view(replace(rec, source_sha256="b" * 64), option["id"])
    assert not enrich_imported_recording_summary(replace(rec, channel_identities=(("EEG F3", "ecg"),))).montage_catalogue


def test_reopen_rebuilds_stale_electrode_structure_without_rewriting_source():
    original = _preview(("EEG T4", "ECG", "EEG F4"))
    snapshot = json.loads(original.import_channel_configuration_snapshot_json)
    snapshot["SignalStructures"][0]["positive_electrode"] = "T4"
    old = replace(original, import_channel_configuration_snapshot_json=json.dumps(snapshot))
    restored = enrich_imported_recording_summary(old)
    column = json.loads(restored.import_channel_configuration_snapshot_json)["SignalStructures"][0]
    assert (column["raw_label"], column["positive_electrode"]) == ("EEG T4", "F3")
    assert json.loads(old.import_channel_configuration_snapshot_json) == snapshot


@pytest.mark.parametrize("raw", [("EEG F3-C3", "ECG", "EEG F4"), ("F3-M1", "ECG", "F4-M2")])
def test_renaming_cannot_turn_bipolar_or_mixed_inputs_into_common_reference(raw):
    rec = enrich_imported_recording_summary(_preview(raw))
    assert not rec.montage_catalogue
    if raw[0] == "EEG F3-C3":
        assert json.loads(rec.import_channel_configuration_snapshot_json)["Channels"][0]["ExpectedKind"] == 2
    with pytest.raises(ValueError):
        read_imported_acquisition_signal_view(rec, "confirm-common-fabricated")


@pytest.mark.parametrize("source", ["edf", "bdf", "mat"])
def test_corrected_sites_drive_saved_and_reopened_formulas(tmp_path, source):
    import hashlib
    import numpy as np
    import pyedflib
    from scipy.io import savemat
    from app.services.recordings.recording_import import EdfBdfImportService, StagedRecordingImport
    from app.services.recordings.recording_input_state import get_recording_input_state
    from app.services.recordings.recording_channel_roles import scientific_channel_names
    from app.services.recordings.recordings import RecordingService
    from app.services.recordings.vepiset_mat import CHANNELS, RATE, convert_vepiset_safe

    path = tmp_path / ("signals.edf" if source == "edf" else "signals.bdf")
    samples = np.arange(RATE) / RATE
    values = np.array([(i + 1) * np.cos(2 * np.pi * (i + 1) * samples) for i in range(len(CHANNELS))])
    provenance = None
    if source == "mat":
        mat = tmp_path / "signals.mat"
        savemat(mat, {"eeg_data": values})
        provenance = json.dumps(convert_vepiset_safe(mat, path, "uV"))
    else:
        bits = 15 if source == "edf" else 23
        fmt = pyedflib.FILETYPE_EDFPLUS if source == "edf" else pyedflib.FILETYPE_BDFPLUS
        with pyedflib.EdfWriter(str(path), len(CHANNELS), fmt) as writer:
            writer.setSignalHeaders([
                dict(label=name, dimension="uV", sample_frequency=RATE, physical_min=-100, physical_max=100,
                     digital_min=-(2**bits), digital_max=2**bits - 1, transducer="", prefilter="")
                for name in CHANNELS
            ])
            writer.writeSamples(values)
    mapped = {"T4": "F4", "C4": "C4", "T6": "T6", "PG1": "Fp1", "F7": "F7", "A1": "A1", "A2": "A2"}
    rows = [dict(RawLabel=name, ScientificLabel=mapped.get(name, name), DisplayName=mapped.get(name, name),
                 Role="eeg" if name in mapped else "unconfirmed", ShowInReview=name != "C4") for name in CHANNELS]
    config = json.dumps({"ImportSignalRows": rows, "DeclareSharedReference": True})
    service = RecordingService(tmp_path / "rec", tmp_path / "data.sqlite3")
    staged = StagedRecordingImport(path, path.name, path.suffix, hashlib.sha256(path.read_bytes()).hexdigest(),
                                   path.stat().st_size)
    saved = EdfBdfImportService(service).publish_standalone(
        staged, channel_configuration_snapshot_json=config, conversion_provenance_json=provenance)
    reopened = RecordingService(service.storage_dir, service.database_path)
    rec = reopened.require_recording(saved.id)
    assert rec.raw_channel_labels == tuple(CHANNELS)
    assert len(set(rec.channels)) == len(CHANNELS)
    assert rec.montage_catalogue == saved.montage_catalogue
    state = get_recording_input_state(reopened, rec.id)
    assert state["columns"][CHANNELS.index("T4")]["positive_electrode"] == "F4"
    assert state["columns"][CHANNELS.index("PG1")]["positive_electrode"] == "Fp1"
    assert state["reference_evidence"]["status"] == "user_declared"
    options = {entry.get("derivation_kind"): entry for entry in rec.montage_catalogue}
    assert [row["name"] for row in options["longitudinal_bipolar"]["formulas"]] == ["Fp1-F7", "F4-C4"]
    with reopened.open_access_session(rec, scientific_channels=False) as session:
        raw = session.read_samples(17, 139).values_v
    np.testing.assert_allclose(raw, values[:, 17:139].T * 1e-6, atol=4e-9, rtol=0)
    signals = {site: raw[:, CHANNELS.index(name)] for name, site in mapped.items()}
    mean = np.mean(list(signals.values()), axis=0)
    ears = (signals["A1"] + signals["A2"]) / 2
    for kind, output, expected in [
        (None, "Fp1", signals["Fp1"]),
        ("average", "F4-AVG", signals["F4"] - mean),
        ("linked_ears", "F4-(A1,A2)", signals["F4"] - ears),
        ("longitudinal_bipolar", "F4-C4", signals["F4"] - signals["C4"]),
        ("transverse_bipolar", "F7-Fp1", signals["F7"] - signals["Fp1"]),
    ]:
        selected = reopened.select_analysis_montage(rec, options[kind]["id"])
        assert output in scientific_channel_names(reopened, selected)
        with reopened.open_access_session(selected) as session:
            actual = session.read_samples(17, 139, [output]).values_v[:, 0]
        np.testing.assert_allclose(actual, expected, atol=1e-18, rtol=0)
