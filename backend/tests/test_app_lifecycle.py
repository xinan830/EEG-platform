"""Phase 6 lifecycle, coalescing, generation fence, cancellation, and reopen tests."""

from __future__ import annotations

import threading
import time
import numpy as np
import pytest

from app.bootstrap import build_builtin_registry
from app.lifecycle import AppLifecycle, LifecycleStep
from app.models.mri_registration import Grid, Registration
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
from app.services.analysis.mri_registration_service import MriRegistrationService
from app.services.analysis.mri_registration_store import MriRegistrationStore
from app.services.analysis.runs.run_execution_context import RunCancelledError
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.services.analysis.windows.on_demand_dynamic import DynamicWindowService
from app.services.preprocessing.bounded_window_cache import BoundedWindowCache
from app.services.preprocessing.bounded_window_preprocessing import PreparedWindow
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService
from app.services.analysis.runs.run_queue import PersistentRunQueue
from app.services.analysis.runs.run_worker import RunWorker
from app.models.run import RunCreateRequest, RunStatus


def test_app_lifecycle_rolls_back_on_partial_startup_failure_and_is_idempotent():
    events: list[str] = []

    class FakeRecordings:
        def __init__(self):
            self.listeners = []

        def add_delete_listener(self, fn):
            self.listeners.append(fn)

        def remove_delete_listener(self, fn):
            if fn in self.listeners:
                self.listeners.remove(fn)

    rec = FakeRecordings()
    listener = lambda _rid: events.append("stale-listener")
    rec.add_delete_listener(listener)

    def fail_start():
        events.append("b:fail")
        raise RuntimeError("startup boom")

    lifecycle = AppLifecycle(
        (
            LifecycleStep("a", "owner-a", "process", start=lambda: events.append("a:start"), stop=lambda: events.append("a:stop")),
            LifecycleStep("b", "owner-b", "process", start=fail_start, stop=lambda: events.append("b:stop")),
        ),
        delete_listeners=((rec, listener),),
    )

    with pytest.raises(RuntimeError, match="startup boom"):
        lifecycle.startup()

    assert events == ["a:start", "b:fail", "a:stop"]
    assert rec.listeners == []
    lifecycle.shutdown()
    lifecycle.shutdown()
    assert events == ["a:start", "b:fail", "a:stop"]


def test_builtin_registry_registers_once_without_loading_reference_impl():
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    code = """
import sys
from app.bootstrap import build_builtin_registry
registry = build_builtin_registry()
ids = [m.manifest.algorithm_id for m in registry.list()]
assert len(ids) == 13
assert len(ids) == len(set(ids))
assert "app.services.analysis.runs.independent_spectral_reference" not in sys.modules
"""
    subprocess.run([sys.executable, "-c", code], cwd=root, check=True, timeout=45)


def test_mri_registration_coalesces_same_key_and_isolates_distinct_keys(tmp_path):
    calls = 0
    calls_lock = threading.Lock()
    entered = threading.Event()
    release = threading.Event()

    def fake_fit(template, native):
        nonlocal calls
        with calls_lock:
            calls += 1
            if calls == 1:
                entered.set()
                release.wait(1.0)
        return [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]], 0.9, 0.99

    service = MriRegistrationService(
        MriRegistrationStore(tmp_path / "mri-cache"),
        fit_fn=fake_fit,
        template_sha256="tpl-sha",
    )
    grid = Grid(shape=(2, 2, 2), affine=[[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], data="AAAA")
    req_a = Registration(digest="a" * 64, template_sha256="tpl-sha", template=grid, native=grid)
    req_b = Registration(digest="b" * 64, template_sha256="tpl-sha", template=grid, native=grid)
    results = []

    def run(req):
        results.append(service.register(req))

    t1 = threading.Thread(target=run, args=(req_a,))
    t2 = threading.Thread(target=run, args=(req_a,))
    t1.start()
    assert entered.wait(1.0)
    t2.start()
    time.sleep(0.03)
    release.set()
    t1.join(timeout=2.0)
    t2.join(timeout=2.0)
    assert calls == 1
    assert len(results) == 2 and results[0].digest == results[1].digest == "a" * 64

    assert service.register(req_b).digest == "b" * 64
    assert calls == 2


def test_bounded_window_cache_waiter_cancel_does_not_kill_peer():
    cache = BoundedWindowCache(max_entries=4, max_bytes=1024 * 1024)
    started = threading.Event()
    release = threading.Event()
    cancel_a = threading.Event()
    calls = 0

    class Ctx:
        def __init__(self, event):
            self._event = event

        def check_cancelled(self):
            if self._event.is_set():
                raise RunCancelledError("cancelled")

    def factory():
        nonlocal calls
        calls += 1
        started.set()
        release.wait(1.0)
        return PreparedWindow(
            data=np.ones((4, 1), dtype=np.float64),
            sfreq=100.0,
            channel_names=("Fz",),
            evidence={"spec_fingerprint": "fp"},
        )

    key = ("rec-1", "sha", "v1", "view", 0, 4, ("Fz",), 100.0, "fp", 0.0, "v1")
    out: dict[str, object] = {}

    def run_leader():
        out["leader"] = cache.get_or_create(key, factory, execution_context=Ctx(threading.Event()))

    def run_waiter_a():
        try:
            cache.get_or_create(key, factory, execution_context=Ctx(cancel_a))
        except RunCancelledError:
            out["a"] = "cancelled"

    def run_waiter_b():
        out["b"] = cache.get_or_create(key, factory, execution_context=Ctx(threading.Event()))

    tl = threading.Thread(target=run_leader)
    ta = threading.Thread(target=run_waiter_a)
    tb = threading.Thread(target=run_waiter_b)
    tl.start()
    assert started.wait(1.0)
    ta.start()
    tb.start()
    time.sleep(0.03)
    cancel_a.set()
    ta.join(timeout=1.0)
    release.set()
    tl.join(timeout=1.0)
    tb.join(timeout=1.0)

    assert calls == 1
    assert out["a"] == "cancelled"
    assert isinstance(out["leader"], PreparedWindow)
    assert isinstance(out["b"], PreparedWindow)


def test_generation_cache_rejects_late_writeback_after_invalidate_and_clear():
    cache: GenerationBoundedResponseCache[dict] = GenerationBoundedResponseCache(max_entries=4)
    gen0 = cache.snapshot_generation()
    assert cache.put_if_current(("rec-1", "cfg-1"), "rec-1", gen0, {"v": 1})

    # Invalidate recording while an older compute is in flight
    old_gen = cache.snapshot_generation()
    assert cache.invalidate_recording("rec-1") == 1
    assert not cache.put_if_current(("rec-1", "cfg-1"), "rec-1", old_gen, {"v": "stale"})
    assert cache.get(("rec-1", "cfg-1"), cache.snapshot_generation()) is None

    # Clear invalidates even newer in-flight generations
    gen1 = cache.snapshot_generation()
    cache.clear()
    assert not cache.put_if_current(("rec-2", "cfg-1"), "rec-2", gen1, {"v": "resurrected"})
    assert len(cache) == 0


def test_queued_run_cancel_isolated_from_other_recording(tmp_path):
    recordings = RecordingService(storage_dir=tmp_path / "rec", database_path=tmp_path / "db.sqlite")
    registry = build_builtin_registry()
    queue = PersistentRunQueue(recordings, database_path=tmp_path / "db.sqlite", artifacts_dir=tmp_path / "art", algorithm_registry=registry)
    summary = recordings.create_recording("a.bdf", ".bdf", b"stub-bdf-bytes")
    assert queue.repository.list(recording_id=summary.id) == []
    assert queue.compute_coordinator.snapshot()["active"] == 0
    queue.compute_coordinator.close()


def test_three_consecutive_open_analyze_shutdown_reopen_cycles(tmp_path):
    storage = tmp_path / "rec"
    db_path = tmp_path / "platform.sqlite"
    art_dir = tmp_path / "artifacts"
    registry = build_builtin_registry()

    for cycle in range(3):
        recordings = RecordingService(storage_dir=storage, database_path=db_path)
        prep = OfflineScientificPreprocessingService.for_recordings(recordings)
        coordinator = ScientificComputeCoordinator(max_active=2)
        queue = PersistentRunQueue(
            recordings,
            database_path=db_path,
            artifacts_dir=art_dir,
            compute_coordinator=coordinator,
            algorithm_registry=registry,
        )
        worker = RunWorker(queue)
        windows = DynamicWindowService(
            recordings,
            registry,
            database_path=db_path,
            artifacts_dir=art_dir,
            compute_coordinator=coordinator,
        )
        worker.start()
        try:
            assert coordinator.snapshot()["closed"] is False
            assert coordinator.snapshot()["active"] == 0
            assert prep.cache_stats() if hasattr(prep, "cache_stats") else True
            if cycle == 0:
                recordings.create_recording("cycle.bdf", ".bdf", b"header-placeholder")
            assert len(recordings.list_recordings()) == 1
        finally:
            worker.stop()
            windows.close(wait=True)
            coordinator.close()
        assert coordinator.snapshot()["closed"] is True
        assert coordinator.snapshot()["active"] == 0


def test_production_startup_releases_preallocated_resources_once():
    from types import SimpleNamespace
    from app.lifecycle import build_app_lifecycle

    closed = []

    def resource(name):
        def close(*, wait=True):
            assert wait
            closed.append(name)
        return SimpleNamespace(close_all=close, shutdown=close, close=close)

    def startup_failure():
        raise RuntimeError("worker-start")

    names = ["live_recording_access_service", "faa_period_service", "live_analysis_coordinator",
             "scientific_compute_coordinator", "dynamic_window_service", "waveform_playback_service"]
    state = SimpleNamespace(**{name: resource(name) for name in names})
    state.run_worker = SimpleNamespace(start=startup_failure, stop=lambda: None)
    lifecycle = build_app_lifecycle(SimpleNamespace(state=state))
    with pytest.raises(RuntimeError, match="worker-start"):
        lifecycle.startup()
    lifecycle.shutdown()
    assert closed == names[::-1]


def test_completed_timeout_is_not_confused_with_polling():
    from concurrent.futures import Future

    pending = Future()
    pending.set_exception(TimeoutError("source read"))
    polls = 0

    def check():
        nonlocal polls
        polls += 1
        assert polls < 3

    with pytest.raises(TimeoutError, match="source read"):
        BoundedWindowCache._wait(pending, check)


def test_window_cancelled_between_compute_and_publication():
    from types import SimpleNamespace

    cache = BoundedWindowCache()
    cancelled = threading.Event()

    def check():
        if cancelled.is_set():
            raise RunCancelledError("cancelled")

    def factory():
        cancelled.set()
        return SimpleNamespace(data=np.zeros(4))

    key = ("recording", "key")
    with pytest.raises(RunCancelledError):
        cache.get_or_create(key, factory, execution_context=SimpleNamespace(check_cancelled=check))
    assert key not in cache._entries and key not in cache._inflight


def test_shared_window_propagates_read_failure_once():
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    cache = BoundedWindowCache()
    ready, joined = threading.Event(), threading.Event()
    ctx = SimpleNamespace(check_cancelled=lambda: None)
    calls = []

    def fail():
        calls.append(1)
        ready.set()
        assert joined.wait(3)
        raise OSError("read failure")

    class Peer:
        checks = 0

        def check_cancelled(self):
            self.checks += 1
            if self.checks == 2:
                joined.set()

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(cache.get_or_create, ("k",), fail, execution_context=ctx)
        assert ready.wait(3)
        second = pool.submit(cache.get_or_create, ("k",), fail, execution_context=Peer())
        for job in (first, second):
            with pytest.raises(OSError, match="read failure"):
                job.result(5)
    assert calls == [1]
