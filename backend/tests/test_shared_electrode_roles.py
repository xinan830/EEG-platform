from __future__ import annotations

import numpy as np
from dataclasses import replace

from app.scientific.electrodes.roles import (
    formula_reference_matcher,
    formula_role_matcher,
    resolve_posterior_roi,
    slice_block_channels,
    synthesize_posterior_roi_signals,
)


def test_formula_role_and_reference_validation_rejects_mismatched_derivations():
    formulas = [
        {"name": "Pz-AVG", "positive": "Pz", "negative_kind": "mean", "negative_labels": ["M1", "M2"]},
        {"name": "O1-AVG", "positive": "O1", "negative_kind": "mean", "negative_labels": ["M1", "M2"]},
        {"name": "O2-AVG", "positive": "O2", "negative_kind": "mean", "negative_labels": ["M1", "M2"]},
        {"name": "F3-AVG", "positive": "F3", "negative_kind": "mean", "negative_labels": ["M1", "M2"]},
        {"name": "F4-AVG", "positive": "F4", "negative_kind": "mean", "negative_labels": ["M1", "M2"]},
        {"name": "Oz-AVG", "positive": "Oz", "negative_kind": "mean", "negative_labels": ["A1", "A2"]},
        {"name": "Fz-AVG", "positive": "Cz", "negative_kind": "mean", "negative_labels": ["M1", "M2"]},
        {"name": "O1-O2", "positive": "O1", "negative_kind": "channel", "negative_labels": ["O2"]},
    ]
    role_matches = formula_role_matcher(formulas)
    same_reference = formula_reference_matcher(formulas)

    assert role_matches("Pz-AVG", "Pz")
    assert not role_matches("Fz-AVG", "Fz")
    assert not role_matches("O1-O2", "O1")
    assert same_reference is not None
    assert same_reference(["Pz-AVG", "O1-AVG", "O2-AVG"])
    assert not same_reference(["Pz-AVG", "Oz-AVG"])
    assert role_matches("F3-AVG", "F3")
    assert role_matches("F4-AVG", "F4")
    assert resolve_posterior_roi(
        ["Pz-AVG", "Oz-AVG", "O1-AVG", "O2-AVG"],
        role_matcher=role_matches,
        reference_matcher=same_reference,
    ).virtual_oz_sources == ("O1-AVG", "O2-AVG")


def test_unused_nan_channel_is_isolated_before_virtual_oz_synthesis():
    raw = np.column_stack((np.full(8, np.nan), np.arange(8.0), np.arange(8.0) + 2.0))
    used, names = slice_block_channels(raw, ["Unused", "O1-REF", "O2-REF"], ["O1-REF", "O2-REF"])
    plan = resolve_posterior_roi(names)
    virtual = synthesize_posterior_roi_signals(used, names, plan)

    assert plan.virtual_oz_sources == ("O1-REF", "O2-REF")
    assert np.isfinite(virtual).all()
    np.testing.assert_array_equal(virtual[:, 0], np.arange(8.0) + 1.0)


def test_role_spectrum_uses_one_shared_preprocessing_pass(tmp_path, monkeypatch):
    from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
    from tests.test_spectrum_service import _provide_data, _service
    import app.services.preprocessing.mapped_preprocessing as mapped

    service, recording = _service(tmp_path)
    sfreq = 250.0
    names = ("Fz", "Pz", "O1", "O2", "Unused")
    times = np.arange(int(30 * sfreq)) / sfreq
    values = np.column_stack([
        15e-6 * np.sin(2 * np.pi * freq * times) for freq in (10, 9, 8, 8.5)
    ] + [np.full(len(times), np.nan)])
    recording = replace(recording, sfreq=sfreq, duration_s=30, channels=names, channel_units=("V",) * len(names))
    _provide_data(monkeypatch, service, values, sfreq, names)

    calls = []
    original = mapped.preprocess_blocks

    def counted(*args, **kwargs):
        calls.append(args[0].shape)
        return original(*args, **kwargs)

    monkeypatch.setattr(mapped, "preprocess_blocks", counted)
    context = _RecordingAlgorithmContext(service, recording)
    try:
        spectrum = context.load_spectrum(
            start_s=0, window_s=30, channels=list(names[:4]),
            filter_low_hz=1, filter_high_hz=50,
            output_low_hz=1, output_high_hz=30,
            quality_policy="per_channel_annotation",
        )
        assert spectrum.psd.shape[0] == 4
        assert all(np.isfinite(spectrum.psd[index]).all() for index in range(4))
        # The canonical cache preprocesses the full source once; the spectrum
        # then selects only its four requested channels, isolating unused NaNs.
        assert calls == [(len(times), len(names))]
    finally:
        context.close()
