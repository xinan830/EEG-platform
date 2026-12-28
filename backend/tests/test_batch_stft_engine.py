"""Numerical, evidence, and provenance parity tests for batched dynamic STFT."""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest

from app.algorithm_runtime.windows import build_dynamic_analysis_frames, execute_ordered_frames
from app.algorithms.stft.config import StftConfig
from app.algorithms.stft.frame import execute_stft_frame, frequency_axis, relative_time_axis
from app.algorithms.stft.runner import StftAlgorithm
from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
from app.services.analysis.spectral_analysis import SpectralAnalysisService
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService


def _make_stft_context(tmp_path, *, duration_s: float, sfreq: float, signal_data_v: np.ndarray, channel_names: list[str]):
    rec_svc = RecordingService(tmp_path / "recordings", tmp_path / "db.sqlite3")
    rec = SimpleNamespace(
        id="rec-stft-1", stored_name="raw.edf", extension=".edf", sfreq=sfreq, sfreq_hz=sfreq,
        duration_s=duration_s, channels=channel_names, channel_names=channel_names,
        raw_channel_labels=None, canonical_channel_labels=None, import_version=1,
        channel_types=tuple("eeg" for _ in channel_names),
        channel_units=tuple("V" for _ in channel_names),
        physical_units=tuple("V" for _ in channel_names),
        source_sha256="sha-stft-1", selected_montage_id=None,
        import_channel_configuration_snapshot_json=None, import_channel_column_mapping_json=None,
        import_montage_configuration_snapshot_json=None, import_acquisition_montage_snapshot_json=None,
        import_montage_catalogue_snapshot_json=None, import_physical_range_overrides_json=None,
        channel_identities=(),
    )
    identity = SimpleNamespace(recording_id="rec-stft-1", source_sha256="sha-stft-1", import_version=1)
    rec_svc.require_recording = lambda _rid: rec
    name_to_idx = {name.casefold(): i for i, name in enumerate(channel_names)}

    @contextmanager
    def _open_session(_r, **_kw):
        def _read_samples(start, end, chs, **_k):
            cols = [name_to_idx[c.casefold()] for c in chs]
            return SimpleNamespace(values_v=signal_data_v[start:end, cols], unavailable_intervals=[])

        yield SimpleNamespace(
            channel_names=tuple(channel_names), sfreq_hz=sfreq, sampling_rate_hz=sfreq,
            sample_count=len(signal_data_v), identity=identity,
            read_samples=_read_samples, _validate_source=lambda: None, close=lambda: None,
        )

    rec_svc.open_access_session = _open_session
    rec_svc.analysis_signal_provenance = lambda _r: {
        "signal_mode": "raw", "analysis_reference": "original_recording_no_software_rereference",
    }
    prep = OfflineScientificPreprocessingService.for_recordings(rec_svc)
    spec_svc = SpectralAnalysisService(rec_svc, prep)
    return _RecordingAlgorithmContext(rec_svc, rec, spectral_analysis=spec_svc), rec, rec_svc


def _assert_close_nested(actual, expected, *, rtol: float = 1e-12, atol: float = 1e-12) -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict)
        assert set(actual) == set(expected)
        for key in expected:
            _assert_close_nested(actual[key], expected[key], rtol=rtol, atol=atol)
        return
    if isinstance(expected, list):
        assert isinstance(actual, list)
        assert len(actual) == len(expected)
        for a, e in zip(actual, expected, strict=True):
            _assert_close_nested(a, e, rtol=rtol, atol=atol)
        return
    if isinstance(expected, (float, np.floating)):
        if np.isnan(expected):
            assert np.isnan(actual)
        else:
            assert np.isclose(float(actual), float(expected), rtol=rtol, atol=atol)
        return
    assert actual == expected


def _reference_dynamic_stft(algorithm: StftAlgorithm, inputs, config: StftConfig):
    window_s = config.window_s or algorithm.manifest.dynamic_policy.default_window_s
    step_s = config.step_s or algorithm.manifest.dynamic_policy.refresh_step_s
    frames = build_dynamic_analysis_frames(
        config.start_s,
        config.end_s,
        duration_s=inputs.duration_s,
        window_s=window_s,
        step_s=step_s,
        minimum_window_s=algorithm.manifest.dynamic_policy.minimum_window_s,
        allow_warmup=algorithm.manifest.dynamic_policy.allow_warmup,
    )
    inner_times = relative_time_axis(inputs.sfreq_hz, window_s)
    frequencies = frequency_axis(inputs.sfreq_hz, config.low_hz, config.high_hz)

    def _run_one(planned):
        frame = execute_stft_frame(inputs, config, planned.window_start_s, planned.window_end_s)
        failure = frame.window_failure
        arrays = frame.arrays if failure is None else {}
        state = planned.state if failure is None else (
            "Unavailable" if frame.window_state == "unavailable" else "Rejected"
        )
        quality = "clean" if failure is None else (
            "unavailable" if state == "Unavailable" else "gate_failed"
        )
        padded = {}
        for name in ("power_linear", "power_db"):
            arr = np.full((inner_times.size, frequencies.size), np.nan)
            if name in arrays:
                vals = np.asarray(arrays[name], dtype=float)
                arr[:len(vals)] = vals
            padded[name] = arr
        return padded, state, quality, frame.failure, frame.window_failure, frame.evidence, frame.provenance

    return execute_ordered_frames(frames, _run_one, None, independent=True)


@pytest.mark.parametrize("window_s,notch_hz", [(5.0, 50.0), (10.0, None)])
def test_batch_stft_matches_reference_per_window_on_clean_and_artifact_windows(tmp_path, window_s, notch_hz):
    sfreq = 200.0
    duration_s = 22.0
    n_samples = int(round(duration_s * sfreq))
    rng = np.random.default_rng(42)
    t = np.arange(n_samples, dtype=np.float64) / sfreq
    signal_v = (
        20e-6 * np.sin(2.0 * np.pi * 10.0 * t)
        + 10e-6 * np.sin(2.0 * np.pi * 50.0 * t)
        + 2e-6 * rng.standard_normal(n_samples)
    )
    signal_v[int(14.0 * sfreq):int(16.0 * sfreq)] += 500e-6
    data_v = np.column_stack([signal_v, 15e-6 * np.sin(2.0 * np.pi * 6.0 * t)])

    ctx, _, _ = _make_stft_context(
        tmp_path, duration_s=duration_s, sfreq=sfreq,
        signal_data_v=data_v, channel_names=["F3-REF", "C4-REF"],
    )
    algorithm = StftAlgorithm()
    config = StftConfig(
        mode="dynamic",
        channel="F3-REF",
        start_s=0.0,
        end_s=duration_s,
        window_s=window_s,
        step_s=1.0,
        low_hz=1.0,
        high_hz=30.0,
        notch_hz=notch_hz,
    )
    inputs = algorithm.resolve_inputs(ctx, config)
    batched = algorithm.execute_dynamic(inputs, config)
    ref_results = _reference_dynamic_stft(algorithm, inputs, config)

    assert len(batched.windows) == len(ref_results)
    assert any(w.state == "Rejected" for w in batched.windows)
    assert any(w.state == "Complete" for w in batched.windows)

    for idx, (win, ref) in enumerate(zip(batched.windows, ref_results, strict=True)):
        ref_arrays, ref_state, ref_quality, _, ref_win_failure, ref_evidence, ref_provenance = ref
        assert win.state == ref_state, f"window {idx} state mismatch"
        assert win.quality == ref_quality, f"window {idx} quality mismatch"
        np.testing.assert_allclose(
            batched.arrays["power_linear"][idx],
            ref_arrays["power_linear"],
            rtol=1e-12,
            atol=1e-24,
            equal_nan=True,
        )
        np.testing.assert_allclose(
            batched.arrays["power_db"][idx],
            ref_arrays["power_db"],
            rtol=1e-12,
            atol=1e-12,
            equal_nan=True,
        )
        if ref_win_failure is None:
            assert win.failure is None
        else:
            assert win.failure is not None
            assert win.failure.code == ref_win_failure.code
            assert win.failure.message == ref_win_failure.message
        _assert_close_nested(win.evidence, ref_evidence, rtol=1e-12, atol=1e-12)
        _assert_close_nested(win.provenance, ref_provenance, rtol=1e-12, atol=1e-12)


def test_batch_stft_opens_access_session_exactly_once(tmp_path, monkeypatch):
    sfreq = 200.0
    duration_s = 15.0
    t = np.arange(int(round(duration_s * sfreq)), dtype=np.float64) / sfreq
    data_v = np.column_stack([20e-6 * np.sin(2.0 * np.pi * 10.0 * t)])
    ctx, _, recordings = _make_stft_context(
        tmp_path, duration_s=duration_s, sfreq=sfreq, signal_data_v=data_v, channel_names=["F3-REF"],
    )
    open_calls = 0
    orig_open = recordings.open_access_session

    def counting_open(*args, **kwargs):
        nonlocal open_calls
        open_calls += 1
        return orig_open(*args, **kwargs)

    monkeypatch.setattr(recordings, "open_access_session", counting_open)
    algorithm = StftAlgorithm()
    config = StftConfig(
        mode="dynamic",
        channel="F3-REF",
        start_s=0.0,
        end_s=duration_s,
        window_s=5.0,
        step_s=1.0,
        low_hz=1.0,
        high_hz=30.0,
        notch_hz=50.0,
    )
    inputs = algorithm.resolve_inputs(ctx, config)
    result = algorithm.execute_dynamic(inputs, config)
    assert len(result.windows) == 12
    assert open_calls == 1


def test_batch_stft_short_window_marks_unavailable_capitalized(tmp_path):
    from app.algorithms.stft.batch import iter_batch_stft_frames

    sfreq = 200.0
    duration_s = 7.0
    t = np.arange(int(round(duration_s * sfreq)), dtype=np.float64) / sfreq
    data_v = np.column_stack([20e-6 * np.sin(2.0 * np.pi * 10.0 * t)])
    ctx, _, _ = _make_stft_context(
        tmp_path, duration_s=duration_s, sfreq=sfreq, signal_data_v=data_v, channel_names=["F3-REF"],
    )
    algorithm = StftAlgorithm()
    config = StftConfig(
        mode="dynamic", channel="F3-REF", start_s=0.0, end_s=duration_s,
        window_s=5.0, step_s=1.0, low_hz=1.0, high_hz=30.0, notch_hz=50.0,
    )
    inputs = algorithm.resolve_inputs(ctx, config)
    batches = list(iter_batch_stft_frames(inputs, config, [(0, 0, 600, 0.0, 3.0, "Partial")]))
    win = batches[0][0]
    assert win.state == "Unavailable"
    assert win.quality == "unavailable"
    assert win.failure is not None
    assert win.failure.code == "STFT_WINDOW_UNAVAILABLE"


def test_stft_runner_accepts_typed_memory_source_without_recording_services():
    from app.algorithm_runtime.batch_inputs import SpectrogramBlock

    reads = []
    samples = 20e-6 * np.sin(2 * np.pi * 10 * np.arange(1400) / 200)

    def read(request):
        reads.append(request)
        return SpectrogramBlock(samples, 0, round(200 * request.context_s), len(samples), 200.0,
                                "memory", "memory-v1", [], {}, 30.0)

    source = SimpleNamespace(channel_names=["F3"], sfreq_hz=200.0, duration_s=7.0,
                             supports_spectrogram_batch=lambda: True, read_spectrogram_batch=read)
    config = StftConfig(mode="dynamic", channel="F3", start_s=0.0, end_s=7.0, window_s=5.0,
                        step_s=1.0, low_hz=1.0, high_hz=30.0, notch_hz=50.0)
    algorithm = StftAlgorithm()
    result = algorithm.execute_dynamic(algorithm.resolve_inputs(source, config), config)
    assert [(r.channel, r.start_sample, r.end_sample) for r in reads] == [("F3", 0, 1400)]
    assert len(result.windows) == 4
    assert all(w.failure is None for w in result.windows)
    psd = result.arrays["power_linear"]
    peak = np.nanargmax(psd[:, 0, :], axis=1)
    np.testing.assert_array_equal(result.axes["frequency_hz"][peak], np.full(4, 10.0))
