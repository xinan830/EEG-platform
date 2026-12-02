"""Focused role, virtual-source and shared-cache boundaries for standalone modules."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from app.scientific.electrodes.analysis_roles import VirtualOz, resolve_electrode_roles
from app.scientific.primitives.spectral import preprocess_offline
from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
from app.services.recordings.recording_access import RecordingAccessSession, RecordingSourceIdentity
from app.services.recordings.recording_samples import ArraySampleReader
from app.services.recordings.virtual_oz_reader import with_virtual_oz
from tests.test_spectrum_service import _provide_data, _service


def _formula(name, positive, negatives=("M1", "M2"), kind="mean"):
    return {"name": name, "positive": positive, "negative_kind": kind, "negative_labels": list(negatives)}


def test_roles_reject_mislabelled_bipolar_and_mixed_references_without_label_fallback():
    formulas = [_formula("Fz-AVG", "Cz"), _formula("Pz-AVG", "Pz"), _formula("Oz-AVG", "Oz")]
    with pytest.raises(ValueError, match="ELECTRODE_ROLES_UNAVAILABLE"):
        resolve_electrode_roles([row["name"] for row in formulas], ["Fz", "Pz", "Oz"], formulas=formulas)
    formulas[0] = _formula("Fz-AVG", "Fz", ("Cz",), "channel")
    with pytest.raises(ValueError, match="ELECTRODE_ROLES_UNAVAILABLE"):
        resolve_electrode_roles([row["name"] for row in formulas], ["Fz", "Pz", "Oz"], formulas=formulas)
    formulas[0] = _formula("Fz-AVG", "Fz", ("A1", "A2"))
    with pytest.raises(ValueError, match="ELECTRODE_ROLES_UNAVAILABLE"):
        resolve_electrode_roles([row["name"] for row in formulas], ["Fz", "Pz", "Oz"], formulas=formulas)


def test_verified_custom_names_and_pair_references_preserve_requested_role_order():
    formulas = [_formula("left", "F3", kind="specifiedpair"), _formula("right", "F4", kind="specifiedpair")]
    plan = resolve_electrode_roles(["right", "left"], ["F3", "F4"], formulas=formulas)
    assert plan.channels == ("left", "right")
    assert plan.validation == "formula_verified"
    assert plan.virtual_oz is None


def test_physical_oz_is_preferred_over_an_earlier_virtual_group():
    names = ["Fz-REF", "Pz-REF", "O1-REF", "O2-REF", "Fz-AVG", "Pz-AVG", "Oz-AVG"]
    plan = resolve_electrode_roles(names, ["Fz", "Pz", "Oz"])
    assert plan.channels == ("Fz-AVG", "Pz-AVG", "Oz-AVG")
    assert plan.validation == "label_only"
    assert plan.virtual_oz is None
    with pytest.raises(ValueError, match="ELECTRODE_ROLES_UNAVAILABLE"):
        resolve_electrode_roles(["Pz-REF", "O1-REF", "O2-AVG"], ["Pz", "Oz"])


def test_virtual_reader_propagates_missing_source_and_cancellation():
    values = np.column_stack((np.arange(10.0), -np.arange(10.0)))
    values[3, 0] = np.nan
    source = RecordingAccessSession(
        RecordingSourceIdentity("test", "hash", "v1"), ArraySampleReader(values, 250, ["O1", "O2"]),
        250, len(values), ["O1", "O2"], (), lambda: None, serialize_reads=False,
    )
    with with_virtual_oz(source, VirtualOz("O1", "O2")) as session:
        block = session.read_samples(2, 6, ["virtual_Oz(O1+O2)"])
        assert block.source_identity != source.identity
        np.testing.assert_array_equal(block.values_v[:, 0], [0, np.nan, 0, 0])
        assert block.unavailable_intervals[0].start_sample == 3

        def cancel():
            raise RuntimeError("cancelled")

        with pytest.raises(RuntimeError, match="cancelled"):
            session.read_samples(0, 5, check_cancelled=cancel)


def test_offline_virtual_oz_precedes_one_shared_filter_pass_and_cache_is_invalidatable(tmp_path, monkeypatch):
    import app.services.preprocessing.mapped_preprocessing as mapped

    service, recording = _service(tmp_path)
    rate = 250.0
    times = np.arange(int(40 * rate)) / rate
    wave = 200e-6 * np.sin(2 * np.pi * 10 * times)
    names = ("Fz-REF", "Pz-REF", "O1-REF", "O2-REF", "Unused")
    raw = np.column_stack((wave / 10, wave / 8, wave, -wave, np.full(len(times), np.nan)))
    recording = replace(recording, sfreq=rate, duration_s=40, channels=names, channel_units=("V",) * len(names))
    _provide_data(monkeypatch, service, raw, rate, names)
    calls = []
    original = mapped.preprocess_blocks

    def counted(source, *args, **kwargs):
        calls.append(np.array(source))
        return original(source, *args, **kwargs)

    monkeypatch.setattr(mapped, "preprocess_blocks", counted)
    context = _RecordingAlgorithmContext(service, recording)
    try:
        first = context.load_electrode_signals(roles=["Fz", "Pz", "Oz"], start_s=0, window_s=30)
        later = context.load_electrode_signals(roles=["Fz", "Pz", "Oz"], start_s=5, window_s=30)
        assert len(calls) == 1
        assert calls[0].shape == (len(times), 5)
        # The fifth column is the raw virtual mean, not the unused NaN channel.
        np.testing.assert_array_equal(calls[0][:, 4], (raw[:, 2] + raw[:, 3]) / 2)
        expected = preprocess_offline(calls[0], rate, notch_hz=50)
        np.testing.assert_allclose(later.values_v, expected[1250:8750], rtol=1e-11, atol=1e-18)
        assert np.isfinite(first.values_v).all()
        assert not first.values_v.flags.writeable
        assert np.max(np.abs(first.role_signal("Oz"))) == 0
        assert np.max(np.abs(first.quality_sources("Oz"))) > 150e-6
        assert first.evidence["shared_preprocessing"]["applied_once"] is True
        assert first.evidence["virtual_oz"]["source_channels"] == ["O1-REF", "O2-REF"]
        assert first.evidence["sample_range"] == {"start_sample": 0, "end_sample": 7500, "sfreq_hz": 250}
        context._offline_preprocessing.invalidate_recording(recording.id)
        context.load_electrode_signals(roles=["Fz", "Pz", "Oz"], start_s=0, window_s=30)
        assert len(calls) == 2
        context.load_electrode_signals(roles=["Fz", "Pz", "Oz"], start_s=0, window_s=30, notch_hz=None)
        assert len(calls) == 3
    finally:
        context.close()


def test_live_roles_isolate_missing_sources_and_reuse_one_filter_pass():
    from app.services.live_analysis.live_electrode_source import prepare_live_electrode_signals
    from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
    from app.services.recordings.sample_access_contract import SampleBlock, UnavailableSampleInterval

    rate = 250.0
    times = np.arange(7500) / rate
    wave = 20e-6 * np.sin(2 * np.pi * 10 * times)
    raw = np.column_stack((wave, wave * 2, wave * 3, wave * 4, np.full(len(times), np.nan)))
    block = SampleBlock(
        SimpleNamespace(stream_revision="stream", schema_revision="schema", montage_revision=1),
        0, len(raw), rate, ("Fz-REF", "Pz-REF", "O1-REF", "O2-REF", "Unused"),
        ("V",) * 5, raw,
        (UnavailableSampleInterval(100, 110, "source_gap", ("fz-ref",)),),
    )
    service = LiveScientificPreprocessingService()
    first = prepare_live_electrode_signals(service, "session", block, roles=["Fz", "Pz", "Oz"])
    second = prepare_live_electrode_signals(service, "session", block, roles=["Fz", "Pz", "Oz"])
    assert service.stats() == {"hits": 1, "misses": 1, "coalesced": 0, "entries": 1}
    assert np.isnan(first.role_signal("Fz")).all()
    assert np.isfinite(first.role_signal("Pz")).all()
    assert first.evidence["shared_preprocessing"]["offline_equivalent"] is False
    expected = preprocess_offline(np.column_stack((raw[:, 1:4], (raw[:, 2] + raw[:, 3]) / 2)), rate, notch_hz=50.)
    np.testing.assert_array_equal(second.role_signal("Oz"), expected[:, 3])
    assert "Unused" not in first.channel_names
    source_gap = replace(block, unavailable_intervals=(
        UnavailableSampleInterval(100, 110, "source_gap", ("o1-ref",)),
    ), source_identity=SimpleNamespace(stream_revision="stream", schema_revision="schema", montage_revision=2))
    missing_oz = prepare_live_electrode_signals(service, "session", source_gap, roles=["Fz", "Pz", "Oz"])
    assert np.isnan(missing_oz.role_signal("Oz")).all()
    assert np.isfinite(missing_oz.role_signal("Fz")).all()
