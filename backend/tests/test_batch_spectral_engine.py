from __future__ import annotations

import math
import zipfile
from types import SimpleNamespace

import numpy as np
from scipy import signal

from app.algorithm_runtime.windows import build_dynamic_analysis_frames
from app.algorithms.rbp.config import RbpConfig
from app.algorithms.rbp.runner import RbpAlgorithm
from app.models.run import AnalysisRun, RunStatus
from app.persistence.clock import utc_now
from app.persistence.repositories.run import RunRepository
from app.scientific.primitives.annotated_spectral import estimate_annotated_channel_psd
from app.scientific.primitives.annotated_spectral import _clipping_mask
from app.scientific.primitives.batch_spectral import estimate_annotated_spectra_batch
from app.scientific.primitives.spectral import preprocess_offline, welch_segments_psd
from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
from app.services.analysis.runs.artifacts import ArtifactStore
from app.services.analysis.window_evidence import decode_window_evidence, encode_window_evidence
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService


def _assert_evidence_close(actual: object, expected: object, *, rtol: float = 1e-12, atol: float = 1e-15) -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict)
        assert set(actual.keys()) == set(expected.keys())
        for key in expected:
            _assert_evidence_close(actual[key], expected[key], rtol=rtol, atol=atol)
        return
    if isinstance(expected, (list, tuple)):
        assert type(actual) is type(expected)
        assert len(actual) == len(expected)
        for a_item, e_item in zip(actual, expected, strict=True):
            _assert_evidence_close(a_item, e_item, rtol=rtol, atol=atol)
        return
    if isinstance(expected, float) and not isinstance(expected, bool):
        assert isinstance(actual, (int, float)) and not isinstance(actual, bool)
        if math.isnan(expected):
            assert math.isnan(float(actual))
        else:
            assert math.isclose(float(actual), expected, rel_tol=rtol, abs_tol=atol)
        return
    assert type(actual) is type(expected)
    assert actual == expected


def test_welch_segments_psd_matches_scipy_welch_across_workers():
    rng = np.random.default_rng(7)
    for n_samples in (800, 801):
        segments = rng.normal(0.0, 20e-6, size=(12, n_samples, 3))
        segments[0, :, 1] = 0.0
        contiguous = np.ascontiguousarray(np.transpose(segments, (0, 2, 1)), dtype=np.float64)
        ref_freqs, ref_psd = signal.welch(
            contiguous, fs=200.0, window="hann", nperseg=n_samples, noverlap=0,
            detrend="constant", scaling="density", axis=-1,
        )
        f1, p1 = welch_segments_psd(segments, 200.0, workers=1)
        f4, p4 = welch_segments_psd(segments, 200.0, workers=4)
        np.testing.assert_allclose(f1, ref_freqs, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(f4, ref_freqs, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(p1, ref_psd, rtol=1e-12, atol=1e-24)
        np.testing.assert_allclose(p4, ref_psd, rtol=1e-12, atol=1e-24)


def test_preprocess_offline_parallel_matches_serial_bit_for_bit():
    rng = np.random.default_rng(11)
    data = rng.normal(0.0, 15e-6, size=(110_000, 4))
    parallel = preprocess_offline(data, 200.0, low_hz=1.0, high_hz=50.0, notch_hz=50.0)
    for c in range(data.shape[1]):
        serial_col = preprocess_offline(data[:, c:c + 1], 200.0, low_hz=1.0, high_hz=50.0, notch_hz=50.0)
        np.testing.assert_array_equal(parallel[:, c], serial_col[:, 0])


def test_batch_annotated_spectra_matches_single_window_estimator():
    rng = np.random.default_rng(23)
    sfreq = 200.0
    data = rng.normal(0.0, 12e-6, size=(15 * 200, 3))
    # Inject spike in ch0 around 6-7s, flatline in ch1 around 9-13s, NaN gap in ch2 around 11-12s.
    data[1250:1270, 0] = 300e-6
    data[1800:2600, 1] = 1e-6
    data[2200:2400, 2] = np.nan

    frames = build_dynamic_analysis_frames(0.0, 15.0, duration_s=15.0, window_s=10.0, step_s=1.0, allow_warmup=True)
    bounds = [(int(np.floor(f.window_start_s * sfreq)), int(round(f.window_end_s * sfreq))) for f in frames]

    chunks = list(estimate_annotated_spectra_batch(
        data, sfreq, bounds, low_hz=1.0, high_hz=50.0, workers=2, chunk_windows=4, chunk_workers=2,
    ))
    assert sum(stop - start for start, stop, _ in chunks) == len(bounds)

    for start, stop, batch in chunks:
        for local_w, (s, e) in enumerate(bounds[start:stop]):
            ref = estimate_annotated_channel_psd(data[s:e], sfreq, low_hz=1.0, high_hz=50.0)
            np.testing.assert_allclose(batch.freqs, ref.freqs, rtol=1e-12, atol=1e-12)
            np.testing.assert_allclose(batch.psd[local_w], ref.psd, rtol=1e-12, atol=1e-24, equal_nan=True)
            assert int(batch.total_segments[local_w]) == ref.total_epochs
            assert int(batch.clean_counts[local_w].min()) == ref.clean_epochs
            for c, ch_qual in enumerate(ref.evidence["channel_quality"]):
                assert batch.channel_reasons[local_w][c] == ch_qual["reasons"]
                assert int(batch.clean_counts[local_w, c]) == ch_qual["clean_segments"]


def test_clipping_mask_matches_separate_extrema_counts_for_constant_and_nonfinite_segments():
    rng = np.random.default_rng(31)
    values = rng.normal(size=(5, 800, 3))
    values[0, :, 0] = 0.0
    values[1, :12, 1] = values[1, 12, 1]
    values[2, 0, 2] = np.nan
    finite_all = np.isfinite(values).all(axis=-2)
    min_vals = np.min(np.where(np.isfinite(values), values, np.inf), axis=-2)
    max_vals = np.max(np.where(np.isfinite(values), values, -np.inf), axis=-2)
    required = max(3, int(np.ceil(values.shape[-2] * 0.01)))
    old_at_min = np.count_nonzero(values == np.expand_dims(min_vals, axis=-2), axis=-2) >= required
    old_at_max = (max_vals != min_vals) & (
        np.count_nonzero(values == np.expand_dims(max_vals, axis=-2), axis=-2) >= required
    )
    expected = finite_all & (old_at_min | old_at_max)

    np.testing.assert_array_equal(
        _clipping_mask(values, finite_all, min_vals, max_vals),
        expected,
    )


def test_clipping_mask_does_not_add_minimum_and_maximum_hits():
    values = np.array([[0.0], [1.0], [2.0], [3.0], [4.0], [5.0]])
    finite_all = np.array([True])
    np.testing.assert_array_equal(
        _clipping_mask(values, finite_all, np.array([0.0]), np.array([5.0])),
        np.array([False]),
    )


def test_rbp_batch_dynamic_matches_serial_path_values_and_evidence(tmp_path):
    sfreq = 200.0
    duration_s = 16.0
    rng = np.random.default_rng(99)
    t = np.arange(int(sfreq * duration_s)) / sfreq
    samples = np.column_stack([
        20e-6 * np.sin(2 * np.pi * 10.0 * t) + rng.normal(0.0, 3e-6, t.size),
        15e-6 * np.sin(2 * np.pi * 6.0 * t) + rng.normal(0.0, 3e-6, t.size),
    ])
    samples[2200:2210, 1] = 260e-6

    rec_svc = RecordingService(tmp_path / "recordings", tmp_path / "db.sqlite3")
    rec_dir = tmp_path / "recordings" / "raw"
    rec_dir.mkdir(parents=True, exist_ok=True)
    rec = SimpleNamespace(
        id="rec-1", stored_name="raw.edf", extension=".edf", sfreq=sfreq, sfreq_hz=sfreq,
        duration_s=duration_s, channels=["C4-A1", "C3-A2"], channel_names=["C4-A1", "C3-A2"],
        raw_channel_labels=None, canonical_channel_labels=None, import_version=1,
        channel_types=("eeg", "eeg"), channel_units=("V", "V"),
        physical_units=("V", "V"), source_sha256="sha-1", selected_montage_id=None,
        import_channel_configuration_snapshot_json=None, import_channel_column_mapping_json=None,
        import_montage_configuration_snapshot_json=None, import_acquisition_montage_snapshot_json=None,
        import_montage_catalogue_snapshot_json=None, import_physical_range_overrides_json=None,
        channel_identities=(),
    )
    rec_svc.require_recording = lambda _rid: rec
    rec_svc.open_access_session = lambda _r, **_kw: SimpleNamespace(
        channel_names=("C4-A1", "C3-A2"), sfreq_hz=sfreq, sampling_rate_hz=sfreq,
        sample_count=len(samples), identity="rec-1",
        read_samples=lambda start, end, chs, **_k: SimpleNamespace(values_v=samples[start:end]),
        _validate_source=lambda: None,
        close=lambda: None,
    )
    rec_svc.analysis_signal_provenance = lambda _r: {
        "signal_mode": "raw", "analysis_reference": "original_recording_no_software_rereference",
    }

    prep = OfflineScientificPreprocessingService.for_recordings(rec_svc)
    from app.services.analysis.spectral_analysis import SpectralAnalysisService
    spec_svc = SpectralAnalysisService(rec_svc, prep)
    algo = RbpAlgorithm()
    cfg = RbpConfig(channel="C4-A1", channels=["C4-A1", "C3-A2"], mode="dynamic", start_s=0.0, end_s=16.0, window_s=10.0, step_s=2.0)

    batch_ctx = _RecordingAlgorithmContext(rec_svc, rec, spectral_analysis=spec_svc)
    batch_inputs = algo.resolve_inputs(batch_ctx, cfg)
    batch_res = algo.execute_dynamic(batch_inputs, cfg)

    serial_ctx = _RecordingAlgorithmContext(rec_svc, rec, spectral_analysis=spec_svc)
    serial_ctx.iter_batch_annotated_spectra = None  # Force serial fallback
    serial_inputs = algo.resolve_inputs(serial_ctx, cfg)
    serial_res = algo.execute_dynamic(serial_inputs, cfg)

    np.testing.assert_allclose(batch_res.axes["time_s"], serial_res.axes["time_s"])
    for key in serial_res.arrays:
        np.testing.assert_allclose(batch_res.arrays[key], serial_res.arrays[key], rtol=1e-12, atol=1e-15, equal_nan=True)
    assert len(batch_res.windows) == len(serial_res.windows)
    for bw, sw in zip(batch_res.windows, serial_res.windows, strict=True):
        assert (bw.start_sample, bw.end_sample, bw.state, bw.quality, bw.failure, bw.provenance) == (
            sw.start_sample, sw.end_sample, sw.state, sw.quality, sw.failure, sw.provenance,
        )
        _assert_evidence_close(bw.evidence, sw.evidence)


def test_canonical_npz_retains_compressed_window_evidence_and_rebuilds_chunks(tmp_path):
    repo = RunRepository(tmp_path / "runs.sqlite3")
    now = utc_now()
    repo.create(AnalysisRun(
        run_id="run-rebuild", recording_id="rec", analysis_type="official_algorithm",
        status=RunStatus.COMPLETED, definition_id="d", definition_version="1",
        scientific_version="1", implementation_version="1", config={}, config_sha256="0" * 64,
        cache_key="k", requested_range={}, channel_mapping={}, reference={},
        filters={}, window={}, quality_rules={}, environment={}, created_at=now, updated_at=now,
    ))
    store = ArtifactStore(repo, tmp_path / "artifacts")
    windows = [SimpleNamespace(evidence={"window": i, "payload": "x" * 200}) for i in range(600)]
    ranges = [{"start_sample": i * 200, "end_sample": (i + 5) * 200} for i in range(len(windows))]
    arrays = {
        "axis_time_s": np.arange(len(windows), dtype=float),
        "psd": np.ones((len(windows), 2), dtype=float),
        "window_evidence_json": encode_window_evidence(windows),
    }
    artifact = store.write_npz("run-rebuild", "official_algorithm", arrays, window_ranges=ranges)
    canonical = store.read_npz(artifact)
    assert "window_evidence_json" in canonical
    assert len(decode_window_evidence(canonical["window_evidence_json"])) == 600

    first_chunk_path = store.root / store._read_window_index(artifact)["chunks"][0]["path"]
    with zipfile.ZipFile(first_chunk_path) as archive:
        info = {item.filename: item for item in archive.infolist()}
        assert info["window_evidence_json.npy"].compress_type == zipfile.ZIP_DEFLATED

    # Delete sidecars and rebuild cleanly via prepare_window_index
    for child in first_chunk_path.parent.iterdir():
        child.unlink()
    first_chunk_path.parent.rmdir()
    store._window_index_path(artifact).unlink()
    store.prepare_window_index(artifact, ranges)
    assert len(decode_window_evidence(store.read_window(artifact, 550)["window_evidence_json"])) == 1


def test_preprocess_blocks_parallel_fast_path_matches_serial():
    from app.scientific.primitives.block_filter import preprocess_blocks

    rng = np.random.default_rng(11)
    source = rng.normal(0.0, 15e-6, size=(120_000, 3))
    source[50_000:50_010, 1] = np.nan
    for notch in (None, 50.0):
        expected = preprocess_offline(source, 200.0, low_hz=1.0, high_hz=50.0, notch_hz=notch)
        actual = np.empty_like(source)
        preprocess_blocks(source, actual, 200.0, np.empty, low_hz=1.0, high_hz=50.0, notch_hz=notch)
        np.testing.assert_allclose(actual, expected, rtol=1e-12, atol=1e-15, equal_nan=True)
