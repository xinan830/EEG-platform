from concurrent.futures import ThreadPoolExecutor
import threading

import numpy as np

from app.scientific.primitives.welch_segment_cache import CachedAnnotatedSegment, WelchSegmentCache
from app.services.analysis.runs.run_execution_context import RunExecutionContext


def _segment(value: float) -> CachedAnnotatedSegment:
    scalar = np.array([value], dtype=np.float64)
    mask = np.array([True])
    return CachedAnnotatedSegment(scalar, mask, scalar, mask, mask, mask, mask, scalar, scalar)


def test_lru_cache_keeps_byte_accounting_consistent_during_concurrent_eviction():
    cache = WelchSegmentCache(max_bytes=216)

    def churn(worker: int) -> None:
        for index in range(1500):
            key = (worker + index) % 12
            cache.put((key,), _segment(float(index)))
            cache.get((key,))

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(churn, range(8)))

    assert cache._bytes == sum(size for _, size in cache._entries.values())
    assert 0 <= cache._bytes <= cache._max_bytes
    assert len(cache._entries) <= cache._max_bytes // 37


def test_run_context_lazily_creates_one_shared_cache_for_parallel_windows():
    context = RunExecutionContext(lambda: False, lambda _: None, None)
    barrier = threading.Barrier(16)

    def get_cache_id(_: int) -> int:
        barrier.wait()
        return id(context.welch_segment_cache)

    with ThreadPoolExecutor(max_workers=16) as pool:
        cache_ids = list(pool.map(get_cache_id, range(16)))
    context.close()

    assert len(set(cache_ids)) == 1


def test_shared_spectrum_coalesces_only_matching_live_sources(monkeypatch):
    from types import SimpleNamespace
    from concurrent.futures import CancelledError
    import pytest
    from app.scientific.primitives import DEFAULT_SPECTRAL_GATEWAY
    from app.services.analysis import shared_spectrum as shared
    from app.services.preprocessing.analysis_preprocess_cache import AnalysisPreprocessCache, PreprocessedRecording

    cache = AnalysisPreprocessCache()
    samples = np.random.default_rng(7).normal(0, 1e-6, (3000, 2))
    source = PreprocessedRecording(samples, 250, ("O1", "O2"))
    cache.put("record", "avg", source)
    started, release, waiting = threading.Event(), threading.Event(), threading.Event()
    original = shared.call_spectrum_estimator
    calls = []

    def counted(*args, **kwargs):
        calls.append(kwargs["window_start_sample"])
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(shared, "call_spectrum_estimator", counted)

    def run(start=0, reverse=False, check=None, mask=None):
        step = -1 if reverse else 1
        return shared.shared_spectrum(
            DEFAULT_SPECTRAL_GATEWAY, samples[start:start+2000, ::step], 250,
            preprocessing=SimpleNamespace(prepared_cache=cache), source_array=samples,
            channel_names=source.channel_names[::step], window_start_sample=start,
            low_hz=1, high_hz=50, quality_policy="per_channel_annotation", check=check, mask_key=mask)

    checks = []
    def cancel_waiter():
        checks.append(1)
        if len(checks) == 2:
            raise CancelledError()

    with ThreadPoolExecutor(3) as pool:
        owner = pool.submit(run)
        assert started.wait(5)
        try:
            follower = pool.submit(run, check=waiting.set)
            assert waiting.wait(5)
            with pytest.raises(CancelledError):
                run(check=cancel_waiter)
        finally:
            release.set()
        a, b = owner.result(), follower.result()
    assert calls == [0]
    a.evidence["channel_quality"].clear()
    assert len(b.evidence["channel_quality"]) == 2
    assert not b.psd.flags.writeable
    np.testing.assert_array_equal(run(reverse=True).psd, b.psd[::-1])
    run(start=250)
    run(mask="rejected")
    run()
    assert len(calls) == 4
    cache.clear_recording("record")
    cache.put("record", "avg", source)
    run()
    assert len(calls) == 5


def test_rejected_duration_counts_union_without_recording_sized_mask():
    from app.scientific.primitives import merge_bad_intervals

    assert merge_bad_intervals([(15, 24), (-5, 7), (4, 10), (17, 18), (10, 11), (6, 3)], 20) == [
        (0, 11), (15, 20)]


def test_cache_does_not_pin_recordings_or_evicted_batch_storage():
    import weakref
    from dataclasses import replace

    cache = WelchSegmentCache()
    source = np.ones((10000, 4))
    token = cache.pin_source(source)
    assert cache.pin_source(source) == token
    batch = np.ones((100, 4, 32))
    refs = weakref.ref(source), weakref.ref(batch)
    cache.put((token,), replace(_segment(1), psd_band=batch[0]))
    del source, batch
    assert all(ref() is None for ref in refs)
    assert cache.get((token,)).psd_band.sum() == 128
    cache.clear()
    assert cache.pin_source(np.zeros((10000, 4))) != token


def test_chunked_welch_preserves_partial_hits_nonfinite_and_unaligned_tail(monkeypatch):
    from app.scientific.primitives import annotated_spectral as spectral

    data = np.random.default_rng(83).normal(0, 1e-6, (4103, 4))
    data[1350, 1] = np.nan
    data[:, 2] = np.inf
    data[-1, 3] = -1e-3
    def evaluate(samples, **kwargs):
        return spectral.estimate_annotated_channel_psd(samples, 250, low_hz=1, high_hz=50, **kwargs)

    reference = evaluate(data)
    monkeypatch.setattr(spectral, "_SEGMENT_INPUT_BYTES", 1)
    cache = WelchSegmentCache()
    options = dict(segment_cache=cache, source_key=(cache.pin_source(data), ()), window_start_sample=0)
    evaluate(data[:2000], **options)
    for actual in (evaluate(data), evaluate(data, **options), evaluate(data, **options)):
        np.testing.assert_array_equal(actual.freqs, reference.freqs)
        np.testing.assert_array_equal(actual.psd, reference.psd)
        assert actual.evidence == reference.evidence
