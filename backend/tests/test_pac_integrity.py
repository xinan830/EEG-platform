"""Regression evidence for precision, isolation, inference availability and cancellation."""

import asyncio
from concurrent.futures import CancelledError
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import ValidationError

from app.api.pac import PacRequestCancelled, _analyze_until_disconnected
from app.models.pac import PacAnalyzeRequest
from app.scientific.contracts.preprocessing import ArtifactRejectionSpec, ManualArtifactSegment
from app.scientific.primitives.gap_filter import filter_clean_segments
from app.scientific.primitives.pac import compute_pac_comodulogram
from app.scientific.primitives.pac_statistics import (
    benjamini_hochberg_fdr, surrogate_p_value, tort_modulation_index,
)
from app.services.analysis.pac_execution import PacExecutionControl
from app.services.analysis.pac_service import PacService, PacUnavailableError
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.services.preprocessing.clean_segment_preparation import prepare_clean_segments


def signal(seconds=20, sfreq=200):
    t = np.arange(int(seconds * sfreq)) / sfreq
    return (np.sin(2 * np.pi * 6 * t) + (1 + np.cos(2 * np.pi * 6 * t))
            * np.sin(2 * np.pi * 32 * t))[:, None] * 1e-5


def test_weak_mi_is_never_rounded_before_inference():
    phase = np.linspace(-np.pi, np.pi, 3600, endpoint=False)
    amplitude = 1 + .0042 * np.cos(phase)
    mi, histogram, reason = tort_modulation_index(phase, amplitude)
    assert reason is None and mi == pytest.approx(1.5103293687561507e-6, abs=1e-18)
    assert mi != round(mi, 6) and sum(histogram) == pytest.approx(1)
    p, status = surrogate_p_value([phase], [amplitude], mi, n_bins=18,
        n_surrogates=200, min_shift_samples=100, rng=np.random.default_rng(42))
    assert (p, status) == (1.0, "ok")
    q = benjamini_hochberg_fdr([1 / 201, .5])
    assert q[0] == 2 / 201 and q[0] != round(q[0], 6)


@pytest.mark.parametrize("key,value", [
    ("phase_freqs_hz", [0]), ("phase_freqs_hz", [float("nan")]),
    ("amp_freqs_hz", [float("inf")]), ("amp_freqs_hz", [20, 20]),
    ("n_bins", 12), ("low_hz", float("inf")), ("channels", []),
    ("channels", ["F3", "f3"]),
])
def test_api_request_rejects_invalid_parameters(key, value):
    with pytest.raises(ValidationError):
        PacAnalyzeRequest(**{key: value})


@pytest.mark.parametrize("kwargs", [
    {"phase_freqs_hz": [0]}, {"amp_freqs_hz": [np.nan]},
    {"phase_freqs_hz": [6, 6]}, {"n_bins": 12}, {"random_seed": -1},
    {"phase_bandwidth_hz": np.inf}, {"min_total_cycles": 0},
])
def test_scientific_boundary_also_validates(kwargs):
    with pytest.raises(ValueError):
        compute_pac_comodulogram(signal(), 200, ["F3"], **kwargs)


def test_manual_rejection_and_nan_do_not_contaminate_other_segments():
    data = signal()
    data[800] = np.nan
    dirty = data.copy()
    dirty[1980:2020] = .01
    spec = ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=300,
        muscle_zscore_threshold=None, manual_segments=(ManualArtifactSegment(1980, 2020),))
    prepared = []
    for source in (data.copy(), dirty):
        target = np.empty_like(source)
        report = prepare_clean_segments(source, target, 200, ("F3",), spec,
            low_hz=1, high_hz=50, notch_hz=50, notch_q=30,
            valid_channel_names=("F3",), check_cancelled=lambda: None)
        assert report.segments and np.isfinite(target).sum() > 3800
        assert np.isnan(target[800]).all() and np.isnan(target[1980:2020]).all()
        prepared.append(target)
    np.testing.assert_array_equal(prepared[0], prepared[1])
    results = [compute_pac_comodulogram(p, 200, ["F3"], phase_freqs_hz=[6],
               amp_freqs_hz=[32], n_surrogates=20) for p in prepared]
    assert results[0] == results[1]


def test_slow_drift_does_not_make_strict_qc_reject_the_whole_recording():
    sfreq = 200
    time_s = np.arange(20 * sfreq) / sfreq
    slow_drift = 1_000e-6 * np.sin(2 * np.pi * 0.2 * time_s)
    eeg = 10e-6 * np.sin(2 * np.pi * 10 * time_s)
    source = (slow_drift + eeg)[:, None]
    target = np.empty_like(source)
    report = prepare_clean_segments(
        source.copy(), target, sfreq, ("F3",),
        ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=300, muscle_zscore_threshold=None),
        low_hz=1, high_hz=40, notch_hz=None, notch_q=30,
        valid_channel_names=("F3",), check_cancelled=lambda: None,
    )
    assert report is not None
    assert report.clean_ratio > 0.95
    assert np.count_nonzero(np.isfinite(target)) > target.size * 0.95


def test_pure_engine_masks_supplied_bad_intervals_before_filtering():
    clean, dirty = signal(), signal()
    dirty[1900:2100] = 100
    kwargs = dict(bad_intervals_samples=[(1900, 2100)], phase_freqs_hz=[6],
                  amp_freqs_hz=[32], n_surrogates=20)
    assert compute_pac_comodulogram(clean, 200, ["F3"], **kwargs) == compute_pac_comodulogram(dirty, 200, ["F3"], **kwargs)


def test_preprocessing_support_and_notch_are_explicit():
    result = compute_pac_comodulogram(signal(), 200, ["F3"], phase_freqs_hz=[6, 12],
        amp_freqs_hz=[32, 44], preprocessing_band_hz=(1, 50), preprocessing_notch_hz=50,
        n_surrogates=0).channels[0]
    assert result.mi_matrix[0][0] is not None
    assert result.unavailable_reason_matrix[0][1] == "PREPROCESSING_NOTCH_INTERSECTION"
    assert result.unavailable_reason_matrix[1][1] == "PREPROCESSING_BAND_UNSUPPORTED"
    assert result.inference_status_matrix[0][0] == "disabled"
    assert result.tested_cell_count == 0


def test_mi_available_but_surrogate_unavailable_is_not_nonsignificant():
    result = compute_pac_comodulogram(signal(6), 200, ["F3"], phase_freqs_hz=[12],
        amp_freqs_hz=[40], bad_intervals_samples=[(240, 300), (540, 600), (840, 900), (1140, 1200)],
        n_surrogates=20)
    channel = result.channels[0]
    assert channel.mi_matrix[0][0] is not None
    assert channel.unavailable_reason_matrix == [[None]]
    assert channel.inference_status_matrix == [["insufficient_segment_length"]]
    assert channel.p_value_matrix == [[None]] and result.family_size == channel.tested_cell_count == 0


def test_cell_p_values_invariant_under_channel_reordering_and_subsetting():
    values = np.column_stack([signal()[:, 0], np.random.default_rng(5).normal(0, 1e-5, 4000)])
    kwargs = dict(phase_freqs_hz=[6], amp_freqs_hz=[32], n_surrogates=25)
    full = compute_pac_comodulogram(values, 200, ["F3", "F4"], **kwargs)
    reordered = compute_pac_comodulogram(values[:, ::-1], 200, ["F4", "F3"], **kwargs)
    single = compute_pac_comodulogram(values[:, :1], 200, ["F3"], **kwargs)
    assert full.channels[0].p_value_matrix == reordered.channels[1].p_value_matrix == single.channels[0].p_value_matrix


def test_scientific_cancel_during_surrogates():
    calls = 0

    def check():
        nonlocal calls
        calls += 1
        if calls == 10:
            raise CancelledError()

    with pytest.raises(CancelledError):
        compute_pac_comodulogram(signal(), 200, ["F3"], phase_freqs_hz=[6],
            amp_freqs_hz=[32], check_cancelled=check)
    assert calls == 10


def service_fixture(monkeypatch):
    import app.services.analysis.pac_service as module
    recording = SimpleNamespace(id="recording", channels=["F3", "F4"], source_sha256="source-hash")
    recordings = SimpleNamespace(require_recording=lambda _: recording,
        analysis_signal_provenance=lambda _: {"source_sha256": "source-hash", "analysis_reference": "REF"})
    monkeypatch.setattr(module, "scientific_channel_names", lambda *_: ["F3", "F4"])
    prepared = SimpleNamespace(data=np.repeat(signal(), 2, axis=1), sfreq=200,
        channel_names=("F3", "F4"), source_identity="source", contract=SimpleNamespace(identity="prepared"))
    captured = []

    def prepare(*args, **kwargs):
        captured.append(kwargs)
        return prepared

    coordinator = ScientificComputeCoordinator()
    service = PacService(recordings, SimpleNamespace(prepare_continuous=prepare), compute_coordinator=coordinator)
    request = PacAnalyzeRequest(window_s=20, phase_freqs_hz=[6], amp_freqs_hz=[32], n_surrogates=0, channel_scope="selected")
    return service, request, captured, coordinator


def test_explicit_pac_window_cannot_silently_clip_to_a_shorter_recording(monkeypatch):
    service, request, _, _ = service_fixture(monkeypatch)
    with pytest.raises(ValueError, match="超出"):
        service.analyze("recording", request.model_copy(update={"window_s": 20.005}))


def test_cache_identity_request_id_ownership_and_selected_channel_scope(monkeypatch):
    service, request, captured, coordinator = service_fixture(monkeypatch)
    first = service.analyze("recording", request, request_id="first")
    first.channels[0].mi_matrix[0][0] = 999
    second = service.analyze("recording", request, request_id="second")
    assert second.channels[0].mi_matrix[0][0] != 999
    assert second.provenance["request_id"] == "second"
    assert first.provenance["request_id"] == "first"
    assert second.channel_names == ["F3"] and second.available_cortical_channels == ["F3", "F4"]
    assert second.provenance["start_sample"] == 0 and second.provenance["end_sample"] == 4000
    assert second.provenance["preprocessing_scope"] == "contiguous_clean_segments"
    assert captured[0]["preprocessing_spec"].filter_spec.scope == "contiguous_clean_segments"
    assert coordinator.snapshot()["active"] == 0


def test_invalidated_or_cancelled_computation_is_never_published(monkeypatch):
    import app.services.analysis.pac_service as module
    service, request, _, coordinator = service_fixture(monkeypatch)
    compute = module.compute_pac_comodulogram

    def invalidate(*args, **kwargs):
        result = compute(*args, **kwargs)
        service.invalidate_recording("recording")
        return result

    monkeypatch.setattr(module, "compute_pac_comodulogram", invalidate)
    with pytest.raises(PacUnavailableError, match="输入已更新"):
        service.analyze("recording", request)
    assert not service._cache
    control = PacExecutionControl()
    control.cancel()
    with pytest.raises(CancelledError):
        service.analyze("recording", request, execution_control=control)
    assert not service._cache and coordinator.snapshot()["active"] == 0


def test_invalidation_during_preparation_rejects_before_scientific_work(monkeypatch):
    service, request, _, coordinator = service_fixture(monkeypatch)
    prepare = service._offline_preprocessing.prepare_continuous

    def invalidate(*args, **kwargs):
        result = prepare(*args, **kwargs)
        service.invalidate_recording("recording")
        return result

    monkeypatch.setattr(service._offline_preprocessing, "prepare_continuous", invalidate)
    monkeypatch.setattr("app.services.analysis.pac_service.compute_pac_comodulogram",
                        lambda *a, **kw: pytest.fail("obsolete input reached science"))
    with pytest.raises(PacUnavailableError):
        service.analyze("recording", request)
    assert not service._cache and coordinator.snapshot()["active"] == 0


def test_http_disconnect_and_task_cancellation_join_worker():
    async def scenario(disconnect):
        started, stopped = Event(), Event()

        def analyze(*args, execution_control, **kwargs):
            started.set()
            try:
                while True:
                    execution_control.check_cancelled()
                    stopped.wait(.002)
            finally:
                stopped.set()

        async def is_disconnected():
            return disconnect and started.is_set()

        request = SimpleNamespace(state=SimpleNamespace(request_id="cancel-test"),
            app=SimpleNamespace(state=SimpleNamespace(pac_service=SimpleNamespace(analyze=analyze))),
            is_disconnected=is_disconnected)
        task = asyncio.create_task(_analyze_until_disconnected(request, "recording", PacAnalyzeRequest()))
        if not disconnect:
            while not started.is_set():
                await asyncio.sleep(.001)
            task.cancel()
        with pytest.raises(PacRequestCancelled if disconnect else asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        assert stopped.is_set()

    asyncio.run(scenario(True))
    asyncio.run(scenario(False))
