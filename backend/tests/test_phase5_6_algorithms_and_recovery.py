"""Targeted verification for Phase 5–6 algorithm eligibility, cache isolation, and legacy recovery."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.core.execution_snapshot_extractors import normalize_reference_label
from app.models.recording import RecordingSummary
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.scientific.primitives import STANDARD_19_EEG_CHANNELS, SourceLocalizationUnavailableError
from app.services.analysis.cortical_inputs import select_cortical_channels, spatial_cache_inputs
from app.services.analysis.montage_formula_validation import resolve_ordered_template_channels
from app.services.analysis.network_preparation import network_provenance
from app.services.recordings.imported_analysis_signals import enrich_imported_recording_summary
from app.services.recordings.recording_input_state import get_recording_input_state
from app.services.recordings.shared_reference_sessions import SharedReferenceSessionStore


class _FakeRecordings:
    def __init__(self, prov: dict, storage_dir=None):
        self._prov = prov
        self.storage_dir = storage_dir
        self._shared_reference_sessions = SharedReferenceSessionStore()

    def analysis_signal_provenance(self, recording):
        return self._prov


def test_network_provenance_rejects_raw_bipolar_and_mixed_reference():
    recs = _FakeRecordings({"signal_mode": "raw"})

    bipolar_rec = RecordingSummary(
        "r-bip", "bip.edf", "bip.edf", ".edf", "",
        channels=("Fp1-F7", "F3-C3"), raw_channel_labels=("Fp1-F7", "F3-C3"),
        channel_types=("eeg", "eeg"), channel_units=("uV", "uV"),
    )
    with pytest.raises(Exception) as bip_exc:
        network_provenance(recs, bipolar_rec)
    assert bip_exc.value.code == "NETWORK_REQUIRES_COMMON_REFERENCE"

    mixed_rec = RecordingSummary(
        "r-mix", "mix.edf", "mix.edf", ".edf", "",
        channels=("F3-M1", "F4-M2"), raw_channel_labels=("F3-M1", "F4-M2"),
        channel_types=("eeg", "eeg"), channel_units=("uV", "uV"),
    )
    with pytest.raises(Exception) as mix_exc:
        network_provenance(recs, mixed_rec)
    assert mix_exc.value.code == "NETWORK_REQUIRES_COMMON_REFERENCE"

    unipolar_rec = RecordingSummary(
        "r-uni", "uni.edf", "uni.edf", ".edf", "",
        channels=("Fp1", "F3"), raw_channel_labels=("Fp1", "F3"),
        channel_types=("eeg", "eeg"), channel_units=("uV", "uV"),
    )
    assert network_provenance(recs, unipolar_rec)["signal_mode"] == "raw"


def test_select_cortical_channels_excludes_bipolar_when_no_formulas():
    sel = select_cortical_channels(
        ["Fp1-F7", "F3"], {"fp1-f7", "f3"}, {}, (), require_single=True, check_cancelled=lambda: None,
    )
    assert sel.channels == ["F3"]
    assert "Fp1-F7" in sel.excluded


def test_normalize_reference_label_distinguishes_user_confirmation_and_drops_substring_guess():
    label, mid = normalize_reference_label(
        {"montage_id": "confirm-common-1234", "snapshot_source": "import_user_confirmation"}
    )
    assert label == "原始导联（用户确认共同参考）"
    assert mid == "confirm-common-1234"

    # Arbitrary montage_id containing 'avg' without formulas must NOT be guessed as AVG
    guessed_label, _ = normalize_reference_label({"montage_id": "custom-avg-experiment"})
    assert guessed_label == "custom-avg-experiment"


def test_paired_metric_never_substitutes_missing_contralateral():
    formulas = [{"name": "F3-REF", "positive": "F3", "negative_kind": "originalhardwarereference", "negative_labels": []}]
    with pytest.raises(ValueError, match="ELECTRODE_ROLES_UNAVAILABLE"):
        resolve_electrode_roles(["F3-REF"], ["F3", "F4"], formulas=formulas)


def test_template_source_localization_rejects_duplicate_alias_before_solver():
    ch19 = list(STANDARD_19_EEG_CHANNELS)
    # Replace nothing, append alias T7 alongside T3 (20 channels with duplicate T3/T7 site)
    names = [*ch19, "T7"]
    formulas = [
        {"name": ch, "positive": ch, "negative_kind": "originalhardwarereference", "negative_labels": []}
        for ch in names
    ]
    rec = SimpleNamespace(channels=tuple(names), selected_montage_id="m-ref")
    recs = _FakeRecordings({"formulas": formulas, "snapshot_sha256": "deadbeef"})
    with pytest.raises(SourceLocalizationUnavailableError) as exc:
        resolve_ordered_template_channels(recs, rec, names, names, "REF")
    assert exc.value.code == "SOURCE_LOCALIZATION_DUPLICATE_ELECTRODE"


def test_spatial_cache_inputs_ignore_display_montage_name_and_track_formulas():
    prov_a = {"snapshot_sha256": "abc", "montage_name": "Display A", "analysis_reference": "REF", "formulas": [{"name": "Fp1"}]}
    prov_b = {"snapshot_sha256": "abc", "montage_name": "Display B", "analysis_reference": "REF", "formulas": [{"name": "Fp1"}]}
    prov_diff = {"snapshot_sha256": "def", "montage_name": "Display A", "analysis_reference": "REF", "formulas": [{"name": "Fp1-F7"}]}
    assert spatial_cache_inputs(prov_a, ["Fp1"], {"fp1"}) == spatial_cache_inputs(prov_b, ["Fp1"], {"fp1"})
    assert spatial_cache_inputs(prov_a, ["Fp1"], {"fp1"}) != spatial_cache_inputs(prov_diff, ["Fp1"], {"fp1"})


def test_legacy_recovery_read_only_cases(tmp_path):
    # Case 1: missing-evidence legacy recording stays unknown, no fake confirmation
    legacy_missing = RecordingSummary(
        "leg-1", "old.edf", "old.edf", ".edf", "",
        import_version="legacy-unversioned", source_sha256="1" * 64,
        channels=("Fp1", "F3"), raw_channel_labels=("Fp1", "F3"),
        channel_types=("eeg", "eeg"), channel_units=("uV", "uV"),
    )
    recs = _FakeRecordings({"signal_mode": "raw"}, storage_dir=tmp_path)
    recs.require_recording = lambda rid: legacy_missing
    state = get_recording_input_state(recs, "leg-1")
    assert state["reference_evidence"]["status"] == "unknown"
    assert state["active_confirmation"] is None
    assert state["montage_catalogue_status"] == "no_acquisition_catalogue"

    # Case 2: misaligned / out-of-bounds NativeChannelIndex degrades safely without crashing
    bad_snapshot = json.dumps({
        "Channels": [{"NativeChannelIndex": 99, "ExpectedKind": 2, "ElectrodeLabel": "Fp1", "IsSelectedForDisplay": True, "DisplayOrder": 0}],
        "ImportReview": [{"DisplayName": "Fp1", "ShowInReview": True}],
    })
    legacy_bad_col = RecordingSummary(
        "leg-2", "bad.edf", "bad.edf", ".edf", "",
        source_sha256="2" * 64,
        channels=("Fp1",), raw_channel_labels=("Fp1",),
        channel_types=("eeg",), channel_units=("uV",),
        import_channel_configuration_snapshot_json=bad_snapshot,
        import_channel_column_mapping_json=json.dumps([{"source_column": 0, "native_channel_index": 99}]),
    )
    degraded = enrich_imported_recording_summary(legacy_bad_col)
    assert degraded.analysis_channels == ()
    assert degraded.montage_catalogue == ()
    # Original snapshot string was NOT mutated
    assert degraded.import_channel_configuration_snapshot_json == bad_snapshot
