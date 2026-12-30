"""Tests for pure signal identity parsing, reference evidence, presentation separation, and role conflicts."""

from __future__ import annotations

import pytest

from app.scientific.contracts.signal_input_identity import (
    evaluate_reference_evidence,
    parse_signal_label,
)
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.services.recordings.channel_presentation import (
    read_channel_presentation,
    save_channel_presentation,
)


def test_parse_spec_labels_preserve_structure_and_raw_tokens():
    # 1. EEG Fp1 -> unipolar, reference unknown
    fp1 = parse_signal_label("EEG Fp1")
    assert fp1.structure == "unipolar"
    assert fp1.positive_electrode == "Fp1"
    assert fp1.reference_hint is None
    assert fp1.physiological_type == "eeg"

    # 2. E FP1-Ref -> strip 'E ', keep Ref as label_hint only
    e_fp1 = parse_signal_label("E FP1-Ref")
    assert e_fp1.structure == "unipolar"
    assert e_fp1.positive_electrode == "Fp1"
    assert e_fp1.reference_hint == "REF"
    assert e_fp1.reference_token_raw == "Ref"
    assert e_fp1.physiological_type == "eeg"

    # 3. Fp1-LE -> preserve LE verbatim, never assume linked ears
    fp1_le = parse_signal_label("Fp1-LE")
    assert fp1_le.structure == "unipolar"
    assert fp1_le.positive_electrode == "Fp1"
    assert fp1_le.reference_hint == "LE"
    assert fp1_le.reference_token_raw == "LE"
    assert "le_token_preserved_verbatim" in fp1_le.notes

    # 4. Fp1-F7 renamed to Fp1 -> stays bipolar!
    bip = parse_signal_label("Fp1-F7", edited_electrode="Fp1")
    assert bip.structure == "bipolar"
    assert bip.positive_electrode == "Fp1"
    assert bip.negative_electrode == "F7"
    assert "original_bipolar_preserved" in bip.notes

    # 5. CH001 unresolved vs edited as Fp1 (reference remains unknown)
    ch1 = parse_signal_label("CH001")
    assert ch1.structure == "unresolved"
    assert ch1.physiological_type == "unconfirmed"
    ch1_edited = parse_signal_label("CH001", edited_electrode="Fp1")
    assert ch1_edited.structure == "unipolar"
    assert ch1_edited.positive_electrode == "Fp1"
    assert ch1_edited.reference_hint is None


def test_corrected_single_sites_keep_reference_and_detect_physical_aliases():
    for suffix in ("", "-REF", "-M1", "-LE", "-GND"):
        parsed = parse_signal_label("EEG T4" + suffix, edited_electrode="F4")
        assert parsed.positive_electrode == "F4"
        assert parsed.reference_token_raw == (suffix[1:] or None)
    assert parse_signal_label("T4", edited_electrode="F4 / C4").structure == "unresolved"
    assert parse_signal_label("T4", edited_electrode="invalid").structure == "unresolved"
    columns = [parse_signal_label("T4"), parse_signal_label("C4", edited_electrode="T8")]
    evidence = evaluate_reference_evidence(columns, eeg_column_indices=[0, 1], user_declared_shared=True)
    assert evidence.status == "conflict"
    assert evidence.unavailable_reason == "duplicate_electrode_roles"


def test_gnd_cannot_be_reference():
    fp1_gnd = parse_signal_label("Fp1-GND")
    assert fp1_gnd.reference_hint == "GND"
    assert "gnd_cannot_be_reference" in fp1_gnd.notes

    ev_hw = evaluate_reference_evidence(
        [parse_signal_label("Fp1"), parse_signal_label("F3")],
        eeg_column_indices=[0, 1],
        hardware_reference="GND",
        hardware_ground="GND",
        has_trusted_snapshot=True,
    )
    assert ev_hw.status == "conflict"
    assert ev_hw.gnd_rejected is True
    assert ev_hw.can_confirm_shared_reference is False


def test_reference_evidence_five_cases():
    # (a) unknown reference
    unknown_cols = [parse_signal_label("Fp1"), parse_signal_label("F3")]
    ev_unknown = evaluate_reference_evidence(unknown_cols, eeg_column_indices=[0, 1])
    assert ev_unknown.status == "unknown"
    assert ev_unknown.can_confirm_shared_reference is True

    # (b) explicit same reference from trusted snapshot
    ev_explicit = evaluate_reference_evidence(
        unknown_cols, eeg_column_indices=[0, 1],
        hardware_reference="Cz", hardware_ground="GND", has_trusted_snapshot=True,
    )
    assert ev_explicit.status == "explicit"
    assert ev_explicit.reference_point == "Cz"
    assert ev_explicit.can_confirm_shared_reference is False

    # (c) shared reference with unknown location (user declared)
    ev_declared = evaluate_reference_evidence(unknown_cols, eeg_column_indices=[0, 1], user_declared_shared=True)
    assert ev_declared.status == "user_declared"
    assert ev_declared.reference_point is None

    # (d) mixed references M1 / M2 conflict
    mixed_cols = [parse_signal_label("F3-M1"), parse_signal_label("F4-M2")]
    ev_mixed = evaluate_reference_evidence(mixed_cols, eeg_column_indices=[0, 1])
    assert ev_mixed.status == "conflict"
    assert ev_mixed.can_confirm_shared_reference is False
    assert ev_mixed.unavailable_reason == "mixed_reference_hints"

    # (e) user declaration vs trusted snapshot conflict
    ev_conflict = evaluate_reference_evidence(
        unknown_cols, eeg_column_indices=[0, 1],
        hardware_reference="Cz", hardware_ground="GND",
        has_trusted_snapshot=True, user_declared_shared=True,
    )
    assert ev_conflict.status == "conflict"
    assert "user_declaration_conflicts_with_trusted_snapshot" in ev_conflict.conflicts


def test_channel_presentation_is_decoupled_from_identity_sidecar(tmp_path):
    save_channel_presentation(
        tmp_path,
        "rec-1",
        "a" * 64,
        [{"source_column": 0, "show_in_review": False, "display_order": 2, "color": "#2563EB"}],
        channel_count=4,
    )
    loaded = read_channel_presentation(tmp_path, "rec-1", "a" * 64)
    assert loaded[0]["show_in_review"] is False
    assert loaded[0]["display_order"] == 2
    assert loaded[0]["color"] == "#2563EB"
    assert read_channel_presentation(tmp_path, "rec-1", "b" * 64) == {}
    assert not (tmp_path / ".channel-identities").exists()


def test_duplicate_required_role_raises_instead_of_first_match():
    formulas = [
        {"name": "F3-REF", "positive": "F3", "negative_kind": "originalhardwarereference", "negative_labels": []},
        {"name": "F3_ALT", "positive": "F3", "negative_kind": "originalhardwarereference", "negative_labels": []},
        {"name": "F4-REF", "positive": "F4", "negative_kind": "originalhardwarereference", "negative_labels": []},
    ]
    with pytest.raises(ValueError, match="ELECTRODE_ROLE_DUPLICATE"):
        resolve_electrode_roles(["F3-REF", "F3_ALT", "F4-REF"], ["F3", "F4"], formulas=formulas)
