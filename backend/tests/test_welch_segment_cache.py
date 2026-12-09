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
