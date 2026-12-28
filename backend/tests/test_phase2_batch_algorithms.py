from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np

from app.algorithms.band_ratio.config import BandRatioConfig
from app.algorithms.band_ratio.runner import BandRatioAlgorithm
from app.algorithms.brainbeat.config import BrainbeatConfig
from app.algorithms.brainbeat.runner import BrainbeatAlgorithm
from app.algorithms.iapf.config import IapfConfig
from app.algorithms.iapf.runner import IapfAlgorithm
from app.algorithms.peak_frequency.config import PeakFrequencyConfig
from app.algorithms.peak_frequency.runner import PeakFrequencyAlgorithm
from app.algorithms.psd.config import PsdConfig
from app.algorithms.psd.runner import PsdAlgorithm
from app.algorithms.stft.config import StftConfig
from app.algorithms.stft.runner import StftAlgorithm
from app.algorithms.theta_beta.config import ThetaBetaConfig
from app.algorithms.theta_beta.runner import ThetaBetaAlgorithm
from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
from app.services.analysis.spectral_analysis import SpectralAnalysisService
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService


def _assert_close_struct(actual: object, expected: object, *, rtol: float = 1e-11, atol: float = 1e-14) -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict)
        assert set(actual.keys()) == set(expected.keys())
        for k in expected:
            _assert_close_struct(actual[k], expected[k], rtol=rtol, atol=atol)
        return
    if isinstance(expected, (list, tuple)):
        assert isinstance(actual, (list, tuple))
        assert len(actual) == len(expected)
        for a, e in zip(actual, expected, strict=True):
            _assert_close_struct(a, e, rtol=rtol, atol=atol)
        return
    if isinstance(expected, float) and not isinstance(expected, bool):
        assert isinstance(actual, (int, float)) and not isinstance(actual, bool)
        if math.isnan(expected):
            assert math.isnan(float(actual))
        else:
            assert math.isclose(float(actual), expected, rel_tol=rtol, abs_tol=atol)
        return
    assert actual == expected


def _build_fixture(tmp_path, *, include_artifact: bool = True):
    sfreq = 200.0
    duration_s = 28.0
    n_samples = int(duration_s * sfreq)
    t = np.arange(n_samples, dtype=np.float64) / sfreq
    rng = np.random.default_rng(123)
    ch_names = ("F3-A2", "C4-A1", "O1-A2", "O2-A1", "Fz", "Pz")
    samples = rng.normal(0.0, 2e-6, size=(n_samples, len(ch_names)))
    samples[:, 0] += 14e-6 * np.sin(2 * np.pi * 6.0 * t)
    samples[:, 1] += 22e-6 * np.sin(2 * np.pi * 10.0 * t)
    samples[:, 2] += 18e-6 * np.sin(2 * np.pi * 10.5 * t)
    samples[:, 3] += 18e-6 * np.sin(2 * np.pi * 10.5 * t)
    samples[:, 4] += 16e-6 * np.sin(2 * np.pi * 5.5 * t)
    samples[:, 5] += 20e-6 * np.sin(2 * np.pi * 10.2 * t)
    if include_artifact:
        samples[1200:2400, 1] = 250e-6  # triggers amplitude_threshold / gate_failed in early windows
        samples[2450:2460, 0] = np.nan

    rec_svc = RecordingService(tmp_path / "recordings", tmp_path / "db.sqlite3")
    rec = SimpleNamespace(
        id="rec-p2", stored_name="raw.edf", extension=".edf", sfreq=sfreq, sfreq_hz=sfreq,
        duration_s=duration_s, channels=list(ch_names), channel_names=list(ch_names),
        raw_channel_labels=None, canonical_channel_labels=None, import_version=1,
        channel_types=("eeg",) * len(ch_names), channel_units=("V",) * len(ch_names),
        physical_units=("V",) * len(ch_names), source_sha256="sha-p2", selected_montage_id=None,
        import_channel_configuration_snapshot_json=None, import_channel_column_mapping_json=None,
        import_montage_configuration_snapshot_json=None, import_acquisition_montage_snapshot_json=None,
        import_montage_catalogue_snapshot_json=None, import_physical_range_overrides_json=None,
        channel_identities=(),
    )
    rec_svc.require_recording = lambda _rid: rec

    def _open(_r, **_kw):
        return SimpleNamespace(
            channel_names=ch_names, sfreq_hz=sfreq, sampling_rate_hz=sfreq,
            sample_count=len(samples), identity="rec-p2",
            read_samples=lambda start, end, chs, **_k: SimpleNamespace(
                values_v=samples[start:end, [ch_names.index(c) for c in chs]]
            ),
            _validate_source=lambda: None, close=lambda: None,
            __enter__=lambda self=None: _open(_r), __exit__=lambda *a: None,
        )

    rec_svc.open_access_session = _open
    rec_svc.analysis_signal_provenance = lambda _r: {
        "signal_mode": "raw", "analysis_reference": "original_recording_no_software_rereference",
    }
    prep = OfflineScientificPreprocessingService.for_recordings(rec_svc)
    spec_svc = SpectralAnalysisService(rec_svc, prep)
    return rec_svc, rec, spec_svc


def _assert_series_parity(algo, cfg, rec_svc, rec, spec_svc, *, execution_context=None):
    batch_ctx = _RecordingAlgorithmContext(rec_svc, rec, spectral_analysis=spec_svc, execution_context=execution_context)
    roi_calls = []
    original = batch_ctx.resolve_batch_posterior_roi

    def resolve_once(channel):
        roi_calls.append(channel)
        return original(channel)

    batch_ctx.resolve_batch_posterior_roi = resolve_once
    batch_res = algo.execute_dynamic(algo.resolve_inputs(batch_ctx, cfg), cfg)
    uses_roi = (isinstance(algo, IapfAlgorithm) or getattr(algo, "individualized", False)
                or getattr(cfg, "frequency_mode", None) == "individualized")
    assert len(roi_calls) == int(uses_roi)

    serial_ctx = _RecordingAlgorithmContext(rec_svc, rec, spectral_analysis=spec_svc, execution_context=execution_context)
    serial_ctx.iter_batch_strict_spectra = None
    serial_ctx.iter_batch_annotated_spectra = None
    serial_res = algo.execute_dynamic(algo.resolve_inputs(serial_ctx, cfg), cfg)

    assert batch_res.unit == serial_res.unit
    assert batch_res.channel == serial_res.channel
    assert batch_res.windows == serial_res.windows
    assert batch_res.quality == serial_res.quality
    assert batch_res.states == serial_res.states
    _assert_close_struct(batch_res.values, serial_res.values)
    _assert_close_struct(batch_res.time_s, serial_res.time_s)
    _assert_close_struct(
        [f.model_dump() if f else None for f in batch_res.failures],
        [f.model_dump() if f else None for f in serial_res.failures],
        rtol=1e-7, atol=1e-10,
    )
    _assert_close_struct(batch_res.point_evidence, serial_res.point_evidence, rtol=1e-7, atol=1e-10)


def test_psd_batch_dynamic_matches_serial_with_cache(tmp_path):
    rec_svc, rec, spec_svc = _build_fixture(tmp_path)
    algo = PsdAlgorithm()
    cfg = PsdConfig(
        channels=["C4-A1", "O1-A2"], mode="dynamic",
        start_s=0.0, end_s=16.0, window_s=10.0, step_s=2.0,
    )
    n_freqs = algo._frequency_axis(200.0, 1.0, 50.0).size
    cached_row = np.ones((2, n_freqs), dtype=float) * 1e-12
    cached_share = np.full((2, 5), 0.2, dtype=float)
    cached = SimpleNamespace(
        identity={"k": 1}, state="ready", output_kind="frequency_series",
        axes={"frequency_hz": algo._frequency_axis(200.0, 1.0, 50.0)},
        axis_units={"frequency_hz": "Hz"},
        arrays={"psd": cached_row, "band_share": cached_share},
        array_units={"psd": "V^2/Hz", "band_share": "ratio"},
        quality="clean", evidence={"source_quality": {"clean_segments": 4}},
    )
    exec_ctx = SimpleNamespace(
        cached_window=lambda s, e: cached if s == 0 and e == 1200 else None,
        check_cancelled=lambda: None,
        advance_completed=lambda _n: None,
    )
    batch_ctx = _RecordingAlgorithmContext(rec_svc, rec, spectral_analysis=spec_svc, execution_context=exec_ctx)
    batch_res = algo.execute_dynamic(algo.resolve_inputs(batch_ctx, cfg), cfg)
    serial_ctx = _RecordingAlgorithmContext(rec_svc, rec, spectral_analysis=spec_svc, execution_context=exec_ctx)
    serial_ctx.iter_batch_annotated_spectra = None
    serial_res = algo.execute_dynamic(algo.resolve_inputs(serial_ctx, cfg), cfg)

    np.testing.assert_allclose(batch_res.axes["frequency_hz"], serial_res.axes["frequency_hz"])
    for key in serial_res.arrays:
        np.testing.assert_allclose(batch_res.arrays[key], serial_res.arrays[key], rtol=1e-12, atol=1e-15, equal_nan=True)
    assert len(batch_res.windows) == len(serial_res.windows)
    for bw, sw in zip(batch_res.windows, serial_res.windows, strict=True):
        assert (bw.start_sample, bw.end_sample, bw.state, bw.quality, bw.failure, bw.provenance) == (
            sw.start_sample, sw.end_sample, sw.state, sw.quality, sw.failure, sw.provenance,
        )
        _assert_close_struct(bw.evidence, sw.evidence)


def test_scalar_algorithms_batch_match_serial(tmp_path):
    rec_svc, rec, spec_svc = _build_fixture(tmp_path)
    _assert_series_parity(
        BandRatioAlgorithm(),
        BandRatioConfig(
            channel="C4-A1", mode="dynamic", start_s=0.0, end_s=16.0, window_s=10.0, step_s=2.0,
            numerator_low_hz=8.0, numerator_high_hz=12.0, denominator_low_hz=4.0, denominator_high_hz=8.0,
        ),
        rec_svc, rec, spec_svc,
    )
    _assert_series_parity(
        PeakFrequencyAlgorithm(),
        PeakFrequencyConfig(
            channel="C4-A1", mode="dynamic", start_s=0.0, end_s=16.0, window_s=10.0, step_s=2.0,
            low_hz=8.0, high_hz=13.0,
        ),
        rec_svc, rec, spec_svc,
    )
    for freq_mode in ("standard", "individualized"):
        _assert_series_parity(
            ThetaBetaAlgorithm(),
            ThetaBetaConfig(
                channel="C4-A1", mode="dynamic", start_s=0.0, end_s=26.0, window_s=20.0, step_s=2.0,
                frequency_mode=freq_mode,
            ),
            rec_svc, rec, spec_svc,
        )
    _assert_series_parity(
        IapfAlgorithm(),
        IapfConfig(channel="O1-A2", mode="dynamic", start_s=0.0, end_s=16.0, window_s=10.0, step_s=2.0),
        rec_svc, rec, spec_svc,
    )
    for individualized in (False, True):
        bb_algo = BrainbeatAlgorithm()
        bb_algo.individualized = individualized
        _assert_series_parity(
            bb_algo,
            BrainbeatConfig(
                channel="Fz", secondary_channel="Pz", mode="dynamic",
                start_s=0.0, end_s=16.0, window_s=10.0, step_s=2.0,
            ),
            rec_svc, rec, spec_svc,
        )


def test_stft_vectorized_spectrogram_matches_reference():
    from app.scientific.primitives.spectral import estimate_spectrogram_with_quality
    from app.scientific.quality.spectral import evaluate_spectral_window
    from scipy import signal

    rng = np.random.default_rng(77)
    data = rng.normal(0.0, 8e-6, size=(2400, 2))
    data[900:950, 0] = 220e-6  # triggers amplitude_threshold
    centers, freqs, spec, quality = estimate_spectrogram_with_quality(data, 200.0, low_hz=1.0, high_hz=30.0)
    assert len(centers) == len(quality) == 9
    seg = 800
    win = signal.get_window("hann", seg)
    full_freqs = np.fft.rfftfreq(seg, 1.0 / 200.0)
    mask = (full_freqs >= 1.0) & (full_freqs <= 30.0)
    for idx, start in enumerate(range(0, 2400 - seg + 1, 200)):
        frame = data[start:start + seg]
        chk = evaluate_spectral_window(frame, seg)
        assert quality[idx]["status"] == chk.status
        assert quality[idx]["reasons"] == list(chk.reasons)
        if chk.status == "clean":
            centered = frame - np.mean(frame, axis=0, keepdims=True)
            tr = np.fft.rfft(centered * win[:, None], axis=0)
            dens = np.abs(tr) ** 2 / (200.0 * np.sum(win ** 2))
            dens[1:-1] *= 2.0
            np.testing.assert_allclose(spec[idx], dens.T[:, mask], rtol=1e-12, atol=1e-20)
        else:
            assert np.isnan(spec[idx]).all()
