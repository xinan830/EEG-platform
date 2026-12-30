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
    snapshot, mapping = _bind_import_rows(rows, raw, kinds)
    return RecordingSummary("sample", "sample.edf", "stored.edf", ".edf", "",
        channels=names, raw_channel_labels=raw, channel_types=tuple(kinds), channel_units=("uV",) * 3,
        source_sha256="a" * 64, import_channel_configuration_snapshot_json=snapshot,
        import_channel_column_mapping_json=mapping)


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


@pytest.mark.parametrize("raw", [("EEG F3-C3", "ECG", "EEG F4"), ("F3-M1", "ECG", "F4-M2")])
def test_renaming_cannot_turn_bipolar_or_mixed_inputs_into_common_reference(raw):
    rec = enrich_imported_recording_summary(_preview(raw))
    assert not rec.montage_catalogue
    if raw[0] == "EEG F3-C3":
        assert json.loads(rec.import_channel_configuration_snapshot_json)["Channels"][0]["ExpectedKind"] == 2
    with pytest.raises(ValueError):
        read_imported_acquisition_signal_view(rec, "confirm-common-fabricated")
