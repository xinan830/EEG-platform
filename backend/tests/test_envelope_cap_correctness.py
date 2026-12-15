"""Root regressions for CAP label identity, dual scales, cancellation and admission."""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Event
import time

import numpy as np
import pytest

import app.scientific.primitives.envelope_cap_clustering as clustering
from app.scientific.primitives.envelope_features import EnvelopeBinRecord, EnvelopeFeatureSet
from app.scientific.primitives import extract_band_envelope_bins, generate_envelope_bin_grid
import app.scientific.primitives.envelope_features as envelope_module
from app.services.analysis.envelope_execution import EnvelopeAnalysisExecutionControl
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator


def _tied_features():
    # Equal occupancy and mean envelope; the third channel is constant.
    raw = np.asarray([[1.0, 5.0, 2.0], [5.0, 1.0, 2.0]] * 6)
    bins = [EnvelopeBinRecord(i, i * 20, (i + 1) * 20, i * .1, (i + 1) * .1,
                              (i + .5) * .1, True, None, float(np.std(row)))
            for i, row in enumerate(raw)]
    return EnvelopeFeatureSet(("F3", "F4", "Cz"), bins, raw, ((0, len(bins)),), 0, 0.0)


@pytest.mark.parametrize("mode", ["channel_zscore", "raw_uv"])
def test_equal_occupancy_and_amplitude_ignore_arbitrary_cluster_ids(monkeypatch, mode):
    features = _tied_features()
    first = clustering.cluster_envelope_cap(features, state_count=2, standardize_mode=mode)
    original_fit = clustering._fit_kmeans

    def permuted_fit(data, k, seed):
        return (original_fit(data, k, seed) + 1) % k

    monkeypatch.setattr(clustering, "_fit_kmeans", permuted_fit)
    permuted = clustering.cluster_envelope_cap(features, state_count=2, standardize_mode=mode)
    assert first.state_labels_per_bin == permuted.state_labels_per_bin
    assert first.transitions == permuted.transitions
    assert [s.pattern_uv for s in first.states] == [s.pattern_uv for s in permuted.states]
    assert first.states[0].pattern_uv == [1.0, 5.0, 2.0]


@pytest.mark.parametrize("mode", ["channel_zscore", "raw_uv"])
def test_both_fit_modes_report_reconstructable_descriptive_z_patterns(mode):
    result = clustering.cluster_envelope_cap(_tied_features(), state_count=2, standardize_mode=mode)
    assert result.channel_scaling["means_uv"] == [3.0, 3.0, 2.0]
    assert result.channel_scaling["stds_uv"] == [2.0, 2.0, 0.0]
    assert result.channel_scaling["z_pattern_basis"] == "selected_valid_bins"
    assert result.states[0].pattern_z == [-1.0, 1.0, None]
    assert result.states[1].pattern_z == [1.0, -1.0, None]
    assert result.channel_scaling["excluded_channel_indices"] == [2]


@pytest.mark.parametrize("cancel_seed", [42, 44, 143, 547])
def test_cancellation_after_native_fit_stops_the_next_operation_and_releases_lease(monkeypatch, cancel_seed):
    cancelled = Event()
    observed = []
    coordinator = ScientificComputeCoordinator(max_active=1)

    def check_cancelled():
        if cancelled.is_set():
            raise CancelledError("CAP regression cancellation")

    def fit(data, k, seed):
        observed.append(seed)
        assert coordinator.snapshot()["active"] == 1
        if seed == cancel_seed:
            cancelled.set()
        return np.arange(len(data), dtype=np.int64) % 2

    monkeypatch.setattr(clustering, "_fit_kmeans", fit)
    control = EnvelopeAnalysisExecutionControl(check_cancelled, compute_coordinator=coordinator)
    with pytest.raises(CancelledError):
        clustering.cluster_envelope_cap(_tied_features(), state_count=2,
            check_cancelled=check_cancelled, batch_chunk_lease=control.batch_chunk_lease)
    assert observed[-1] == cancel_seed
    snapshot = coordinator.snapshot()
    assert snapshot["active"] == 0
    assert snapshot["metrics"]["acquired"]["batch"] == snapshot["metrics"]["completed"]["batch"]


def test_interactive_request_is_admitted_between_independent_fits(monkeypatch):
    coordinator = ScientificComputeCoordinator(max_active=1)
    control = EnvelopeAnalysisExecutionControl(lambda: None, compute_coordinator=coordinator)
    admitted = Event()
    order = []
    workers = []

    def interactive():
        with coordinator.acquire("interactive"):
            order.append("interactive")
            admitted.set()

    with ThreadPoolExecutor(max_workers=1) as pool:
        def fit(data, k, seed):
            order.append(seed)
            if seed == 42:
                workers.append(pool.submit(interactive))
                deadline = time.monotonic() + 3.0
                while coordinator.snapshot()["waiting"]["interactive"] == 0:
                    assert time.monotonic() < deadline, "interactive worker failed to queue"
                    time.sleep(.001)
            else:
                assert admitted.is_set(), "batch retained admission across independent fits"
            return np.arange(len(data), dtype=np.int64) % 2

        monkeypatch.setattr(clustering, "_fit_kmeans", fit)
        result = clustering.cluster_envelope_cap(_tied_features(), state_count=2,
            batch_chunk_lease=control.batch_chunk_lease)
        for worker in workers:
            worker.result(timeout=3)
    assert order[:3] == [42, "interactive", 44]
    assert result.mean_ari == 1.0
    assert coordinator.snapshot()["active"] == 0


def test_per_operation_leases_preserve_envelope_values_absolute_times_and_channel_order(monkeypatch):
    times = np.arange(2400) / 200.0
    data = np.column_stack([(10 + i + np.sin(times)) * 1e-6 * np.sin(2 * np.pi * 10 * times)
                            for i in range(3)])
    grid = generate_envelope_bin_grid(start_s=3.003, end_s=10.0, total_samples=len(data),
                                     sfreq_hz=200.0, envelope_bin_ms=100.0)
    view = data[grid.start_sample:grid.end_sample]
    kwargs = dict(data_offset_sample=grid.start_sample, channel_indices=[2, 0, 1],
                  bad_intervals_samples=[(1200, 1300)])
    reference = extract_band_envelope_bins(view, 200.0, ("O1", "F3", "F4"), grid, **kwargs)
    coordinator = ScientificComputeCoordinator(max_active=1)
    control = EnvelopeAnalysisExecutionControl(lambda: None, compute_coordinator=coordinator)
    for name in ("sosfiltfilt", "hilbert"):
        original = getattr(envelope_module.signal, name)

        def guarded(*args, _operation=original, **kw):
            assert coordinator.snapshot()["active"] == 1
            return _operation(*args, **kw)

        monkeypatch.setattr(envelope_module.signal, name, guarded)
    actual = extract_band_envelope_bins(view, 200.0, ("O1", "F3", "F4"), grid,
        batch_chunk_lease=control.batch_chunk_lease, **kwargs)
    np.testing.assert_array_equal(reference.bin_features_uv, actual.bin_features_uv)
    assert actual.bins == reference.bins
    assert actual.valid_runs == reference.valid_runs
    assert actual.bins[0].start_sample == 601
    assert coordinator.snapshot()["metrics"]["acquired"]["batch"] == 4
    assert coordinator.snapshot()["active"] == 0
