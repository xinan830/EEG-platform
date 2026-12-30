"""Tests for derived montage formulas, exact numeric checks, and session-scoped confirmation."""

from __future__ import annotations

import numpy as np
import pytest

from app.models.recording import RecordingSummary
from app.scientific.contracts.signal_input_identity import (
    evaluate_reference_evidence,
    parse_signal_label,
)
from app.services.recordings.acquisition_analysis_signals import (
    AcquisitionMontageSampleReader,
    AcquisitionSignal,
    AcquisitionSignalView,
)
from app.services.recordings.derived_montage_engine import (
    build_standard_derived_options,
    validate_custom_derived_formulas,
)
from app.services.recordings.shared_reference_sessions import (
    SharedReferenceError,
    SharedReferenceSessionStore,
)


def _rec(recording_id: str = "rec-a", sha: str = "a" * 64) -> RecordingSummary:
    return RecordingSummary(
        id=recording_id,
        original_name="sample.edf",
        stored_name=f"{recording_id}.edf",
        extension=".edf",
        created_at="2026-12-30T00:00:00Z",
        source_sha256=sha,
        channels=("Fp1", "F7", "Cz", "M1", "M2"),
        raw_channel_labels=("Fp1", "F7", "Cz", "M1", "M2"),
        channel_types=("eeg",) * 5,
        channel_units=("uV",) * 5,
    )


def test_derived_formula_exact_spec_values():
    labels = ("Fp1", "F7", "Cz", "M1", "M2")
    parsed = [parse_signal_label(lbl) for lbl in labels]
    ev = evaluate_reference_evidence(parsed, eeg_column_indices=range(5), user_declared_shared=True)

    specs = [
        {"name": "Fp1", "positive": "Fp1", "negative_kind": "originalhardwarereference", "negative_labels": []},
        {"name": "Fp1-AVG", "positive": "Fp1", "negative_kind": "mean", "negative_labels": ["Fp1", "F7", "Cz"]},
        {"name": "Fp1-(M1,M2)", "positive": "Fp1", "negative_kind": "specifiedpair", "negative_labels": ["M1", "M2"]},
        {"name": "Fp1-F7", "positive": "Fp1", "negative_kind": "channel", "negative_labels": ["F7"]},
        {"name": "F7-Fp1", "positive": "F7", "negative_kind": "channel", "negative_labels": ["Fp1"]},
        {"name": "Fp1-Cz", "positive": "Fp1", "negative_kind": "channel", "negative_labels": ["Cz"]},  # shared positive!
    ]
    signals, _ = validate_custom_derived_formulas(
        specs, parsed, labels, eeg_indices=range(5), require_shared_reference=True, reference_evidence=ev
    )

    class _RawReader:
        sfreq = 100.0
        sample_count = 1
        names = labels

        def read(self, start, stop, channels=None, check_cancelled=None):
            row = np.array([[10e-6, 4e-6, 1e-6, 2e-6, 6e-6]], dtype=np.float64)
            return row[:, channels] if channels is not None else row

        def source_gaps(self, start, stop):
            return ()

        def close(self):
            return None

    out = AcquisitionMontageSampleReader(_RawReader(), AcquisitionSignalView(signals, {})).read(0, 1)[0] * 1e6
    np.testing.assert_allclose(out, [10.0, 5.0, 6.0, 6.0, -6.0, 9.0], atol=1e-12)


def test_derived_formula_rejections_and_missing_m2():
    labels = ("Fp1", "F7", "M1")
    parsed = [parse_signal_label(lbl) for lbl in labels]
    ev = evaluate_reference_evidence(parsed, eeg_column_indices=range(3), user_declared_shared=True)

    # Missing M2 must NOT silently degrade to single ear M1
    options = build_standard_derived_options(parsed, labels, eeg_indices=range(3), reference_evidence=ev, recording_id="r1")
    ears = next(item for item in options if item["derivation_kind"] == "linked_ears")
    assert ears["available"] is False
    assert ears["unavailable_reason"] == "required_reference_member_missing:M2"

    # Bad reference member rejected
    with pytest.raises(ValueError, match="DERIVED_MONTAGE_BAD_REFERENCE"):
        validate_custom_derived_formulas(
            [{"name": "Fp1-F7", "positive": "Fp1", "negative_kind": "channel", "negative_labels": ["F7"]}],
            parsed, labels, eeg_indices=range(3), bad_channels=["F7"], reference_evidence=ev,
        )

    # Duplicate output rejected
    with pytest.raises(ValueError, match="DERIVED_MONTAGE_DUPLICATE_OUTPUT"):
        validate_custom_derived_formulas(
            [
                {"name": "Fp1-F7", "positive": "Fp1", "negative_kind": "channel", "negative_labels": ["F7"]},
                {"name": "Fp1-F7", "positive": "Fp1", "negative_kind": "channel", "negative_labels": ["F7"]},
            ],
            parsed, labels, eeg_indices=range(3), reference_evidence=ev,
        )

    # Cyclic / derived-to-derived dependency rejected
    with pytest.raises(ValueError, match="DERIVED_MONTAGE_CYCLE"):
        validate_custom_derived_formulas(
            [{"name": "Fp1", "positive": "Fp1", "negative_kind": "channel", "negative_labels": ["F7"]}],
            parsed, labels, eeg_indices=range(3), reference_evidence=ev,
        )

    # Deriving from original bipolar source rejected
    bip_parsed = [parse_signal_label("Fp1-F7"), parse_signal_label("F3-C3")]
    bip_ev = evaluate_reference_evidence(bip_parsed, eeg_column_indices=[0, 1])
    with pytest.raises(ValueError, match="DERIVED_MONTAGE_DOUBLE_REREFERENCE"):
        validate_custom_derived_formulas(
            [{"name": "Out", "positive": "Fp1-F7", "negative_kind": "originalhardwarereference", "negative_labels": []}],
            bip_parsed, ("Fp1-F7", "F3-C3"), eeg_indices=[0, 1], require_shared_reference=False, reference_evidence=bip_ev,
        )


def test_session_confirmation_anti_forgery_replay_revoke_and_reopen():
    store = SharedReferenceSessionStore()
    rec_a = _rec("rec-a", "a" * 64)
    rec_b = _rec("rec-b", "b" * 64)
    parsed = [parse_signal_label("Fp1"), parse_signal_label("F7")]
    ev = evaluate_reference_evidence(parsed, eeg_column_indices=[0, 1])

    # Cannot verify before confirming
    with pytest.raises(SharedReferenceError) as exc:
        store.verify(rec_a, role_fingerprint="fp-1")
    assert exc.value.code == "SHARED_REFERENCE_NOT_CONFIRMED"

    conf = store.confirm(rec_a, role_fingerprint="fp-1", reference_evidence=ev)
    assert conf.selection_revision == 1
    assert store.verify(rec_a, role_fingerprint="fp-1", confirmation_id=conf.confirmation_id).confirmation_id == conf.confirmation_id

    # Forged confirmation ID rejected
    with pytest.raises(SharedReferenceError) as exc:
        store.verify(rec_a, role_fingerprint="fp-1", confirmation_id="srconf-forged")
    assert exc.value.code == "SHARED_REFERENCE_CONFIRMATION_INVALID"

    # Cross-recording replay rejected
    with pytest.raises(SharedReferenceError) as exc:
        store.verify(rec_b, role_fingerprint="fp-1", confirmation_id=conf.confirmation_id)
    assert exc.value.code == "SHARED_REFERENCE_NOT_CONFIRMED"

    # Identity change invalidates confirmation
    with pytest.raises(SharedReferenceError) as exc:
        store.verify(rec_a, role_fingerprint="fp-2", confirmation_id=conf.confirmation_id)
    assert exc.value.code == "SHARED_REFERENCE_REVISION_STALE"

    # Re-confirm and revoke
    conf2 = store.confirm(rec_a, role_fingerprint="fp-2", reference_evidence=ev)
    store.revoke(rec_a.id, confirmation_id=conf2.confirmation_id)
    with pytest.raises(SharedReferenceError):
        store.verify(rec_a, role_fingerprint="fp-2", confirmation_id=conf2.confirmation_id)

    # New store instance (restart / reopen) never auto-confirms
    fresh_store = SharedReferenceSessionStore()
    with pytest.raises(SharedReferenceError):
        fresh_store.verify(rec_a, role_fingerprint="fp-2", confirmation_id=conf2.confirmation_id)
