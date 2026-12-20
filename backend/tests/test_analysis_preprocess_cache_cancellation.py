"""Independent caller cancellation when continuous preparations share one flight."""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Event

import numpy as np
import pytest

from app.services.preprocessing.analysis_preprocess_cache import AnalysisPreprocessCache, PreprocessedRecording


@pytest.mark.parametrize("cancel_type", [CancelledError, RuntimeError])
def test_cancelled_owner_does_not_cancel_live_waiter(cancel_type):
    cache = AnalysisPreprocessCache()
    entered, joined, cancel_owner = Event(), Event(), Event()
    value = PreprocessedRecording(np.ones((10, 2)), 200.0, ("F3", "F4"))
    attempts = []
    waiter_checks = 0

    def check_owner():
        if cancel_owner.is_set():
            raise cancel_type("owner cancelled")

    def owner_factory():
        attempts.append("owner")
        entered.set()
        assert cancel_owner.wait(3)
        check_owner()

    def check_waiter():
        nonlocal waiter_checks
        waiter_checks += 1
        if waiter_checks >= 2:
            joined.set()

    def waiter_factory():
        attempts.append("waiter")
        return value

    with ThreadPoolExecutor(max_workers=2) as pool:
        owner = pool.submit(cache.get_or_create, "recording", "identity", owner_factory,
                            check_cancelled=check_owner)
        try:
            assert entered.wait(3)
            waiter = pool.submit(cache.get_or_create, "recording", "identity", waiter_factory,
                                 check_cancelled=check_waiter)
            assert joined.wait(3)
        finally:
            cancel_owner.set()
        with pytest.raises(cancel_type, match="owner cancelled"):
            owner.result(timeout=3)
        assert waiter.result(timeout=3) is value

    assert attempts == ["owner", "waiter"]
    assert cache.get("recording", "identity") is value
    assert not value.data.flags.writeable
    assert not cache._inflight


@pytest.mark.parametrize("error", [ValueError("invalid science"), TimeoutError("read timeout")])
def test_shared_preparation_failure_is_propagated_without_retry(error):
    cache = AnalysisPreprocessCache()
    entered, joined, release = Event(), Event(), Event()
    waiter_checks = 0

    def factory():
        entered.set()
        assert release.wait(3)
        raise error

    def check_waiter():
        nonlocal waiter_checks
        waiter_checks += 1
        if waiter_checks >= 2:
            joined.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        owner = pool.submit(cache.get_or_create, "recording", "identity", factory)
        try:
            assert entered.wait(3)
            waiter = pool.submit(cache.get_or_create, "recording", "identity",
                                 lambda: pytest.fail("scientific errors must not retry"),
                                 check_cancelled=check_waiter)
            assert joined.wait(3)
        finally:
            release.set()
        for future in (owner, waiter):
            assert future.exception(timeout=3) is error
    assert not cache._inflight


def test_oversize_and_cancelled_preparations_preserve_reusable_sources():
    cache = AnalysisPreprocessCache(max_resident_bytes=128)
    small = PreprocessedRecording(np.ones((8, 1)), 250, ("O1",))
    cache.put("small", "ref", small)
    large = PreprocessedRecording(np.ones((32, 1)), 250, ("O1",))
    assert cache.get_or_create("large", "ref", lambda: large) is large
    assert cache.get("large", "ref") is None
    assert cache.get("small", "ref") is small

    stopped = Event()
    def prepare():
        stopped.set()
        return small

    def check():
        if stopped.is_set():
            raise CancelledError()

    with pytest.raises(CancelledError):
        cache.get_or_create("other", "avg", prepare, check_cancelled=check)
    assert cache.get("other", "avg") is None
    assert not cache._inflight
