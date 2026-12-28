"""Concurrency boundaries for the shared offline scientific compute gate."""

from __future__ import annotations

import threading
import time

from app.services.analysis.runs.run_execution_context import RunCancelledError, RunExecutionContext
from app.services.analysis.scientific_compute_coordinator import (
    ScientificComputeCoordinator,
    ScientificComputeCoordinatorClosed,
)


def test_full_cache_wait_releases_batch_slot_for_interactive_window():
    coordinator = ScientificComputeCoordinator(max_active=1, wait_poll_s=0.005)
    provider_started = threading.Event()
    interactive_acquired = threading.Event()
    release_provider = threading.Event()
    errors: list[BaseException] = []

    def provider(_start: int, _end: int, *, check_cancelled):
        provider_started.set()
        while not release_provider.wait(0.005):
            check_cancelled()
        return {"source": "on_demand"}

    context = RunExecutionContext(
        lambda: False,
        lambda _completed: None,
        1,
        cached_window_provider=provider,
        compute_coordinator=coordinator,
    )
    def wait_for_cache() -> None:
        try:
            context.window_started()
            assert context.cached_window(0, 100) == {"source": "on_demand"}
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    cache_thread = threading.Thread(target=wait_for_cache)
    cache_thread.start()
    assert provider_started.wait(1.0)

    interactive_lease = coordinator.acquire("interactive", lambda: None)
    try:
        interactive_acquired.set()
    finally:
        interactive_lease.release()
    release_provider.set()
    cache_thread.join(timeout=1.0)
    context.window_completed()

    assert interactive_acquired.is_set()
    assert not cache_thread.is_alive()
    assert errors == []
    assert coordinator.snapshot()["active"] == 0


def test_full_cache_miss_reacquires_batch_slot_for_numerical_work():
    coordinator = ScientificComputeCoordinator(max_active=1)
    context = RunExecutionContext(
        lambda: False,
        lambda _completed: None,
        1,
        cached_window_provider=lambda _start, _end, *, check_cancelled: None,
        compute_coordinator=coordinator,
    )
    context.window_started()
    assert coordinator.snapshot()["active"] == 1

    assert context.cached_window(0, 100) is None
    assert coordinator.snapshot()["active"] == 1

    context.window_completed()
    assert coordinator.snapshot()["active"] == 0


def test_full_cache_wait_honours_cancellation():
    coordinator = ScientificComputeCoordinator(max_active=1, wait_poll_s=0.005)
    cancelled = threading.Event()
    provider_started = threading.Event()
    errors: list[BaseException] = []

    def provider(_start: int, _end: int, *, check_cancelled):
        provider_started.set()
        while True:
            check_cancelled()
            time.sleep(0.005)

    context = RunExecutionContext(
        cancelled.is_set,
        lambda _completed: None,
        1,
        cached_window_provider=provider,
        compute_coordinator=coordinator,
    )
    def wait_for_cache() -> None:
        try:
            context.window_started()
            context.cached_window(0, 100)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=wait_for_cache)
    thread.start()
    assert provider_started.wait(1.0)
    cancelled.set()
    thread.join(timeout=1.0)
    context.close()

    assert not thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], RunCancelledError)
    assert coordinator.snapshot()["active"] == 0


def test_close_wakes_waiting_acquire():
    coordinator = ScientificComputeCoordinator(max_active=1, wait_poll_s=0.005)
    holder = coordinator.acquire("batch")
    errors: list[BaseException] = []

    def wait_for_slot() -> None:
        try:
            coordinator.acquire("interactive")
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=wait_for_slot)
    thread.start()
    time.sleep(0.02)
    coordinator.close()
    thread.join(timeout=1.0)
    holder.release()

    assert not thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], ScientificComputeCoordinatorClosed)
    assert coordinator.snapshot()["closed"] is True
    assert coordinator.snapshot()["active"] == 0


def test_interactive_burst_gives_waiting_batch_a_turn():
    coordinator = ScientificComputeCoordinator(
        max_active=1, interactive_burst_limit=4, wait_poll_s=0.005,
    )
    holder = coordinator.acquire("interactive")
    batch_acquired = threading.Event()
    interactive_acquired = threading.Event()
    acquired_lanes: list[str] = []
    acquired_lanes_lock = threading.Lock()
    errors: list[BaseException] = []

    def wait_for_batch() -> None:
        try:
            lease = coordinator.acquire("batch")
            with acquired_lanes_lock:
                acquired_lanes.append("batch")
            batch_acquired.set()
            lease.release()
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    def wait_for_interactive() -> None:
        try:
            lease = coordinator.acquire("interactive")
            with acquired_lanes_lock:
                acquired_lanes.append("interactive")
            lease.release()
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)
        finally:
            interactive_acquired.set()

    batch_thread = threading.Thread(target=wait_for_batch)
    batch_thread.start()
    interactive_threads = [threading.Thread(target=wait_for_interactive) for _ in range(4)]
    for thread in interactive_threads:
        thread.start()

    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        waiting = coordinator.snapshot()["waiting"]
        if waiting == {"interactive": 4, "batch": 1}:
            break
        time.sleep(0.001)
    assert coordinator.snapshot()["waiting"] == {"interactive": 4, "batch": 1}
    holder.release()

    batch_thread.join(timeout=1.0)
    for thread in interactive_threads:
        thread.join(timeout=1.0)
    coordinator.close()

    assert batch_acquired.is_set()
    assert interactive_acquired.is_set()
    assert all(not thread.is_alive() for thread in [batch_thread, *interactive_threads])
    assert errors == []
    metrics = coordinator.snapshot()["metrics"]
    assert metrics["acquired"]["batch"] == 1
    assert metrics["waited"]["batch"] == 1
    assert metrics["max_wait_s"]["batch"] > 0
    assert metrics["completed"]["interactive"] == 5
    assert metrics["completed"]["batch"] == 1
    assert metrics["batch_yields"] >= 1
    assert metrics["max_hold_s"]["interactive"] >= 0
    assert acquired_lanes.index("batch") >= 3



def test_batch_grant_resets_burst_even_with_another_slot_active():
    gate = ScientificComputeCoordinator(max_active=2, interactive_burst_limit=1)
    first = gate.acquire("interactive")
    with gate.acquire("batch"):
        assert gate.snapshot()["interactive_since_batch"] == 0
        first.release()
        with gate.acquire("interactive"):
            assert gate.snapshot()["active"] == 2
    assert gate.snapshot()["interactive_since_batch"] == 1
    assert gate.snapshot()["metrics"]["waited"] == {"batch": 0, "interactive": 0}


def test_exception_releases_slot_and_close_is_idempotent():
    import pytest

    gate = ScientificComputeCoordinator(max_active=1, wait_poll_s=0.005)
    with pytest.raises(RuntimeError, match="boom"):
        with gate.acquire("interactive"):
            assert gate.snapshot()["active"] == 1
            raise RuntimeError("boom")
    assert gate.snapshot()["active"] == 0
    with gate.acquire("batch"):
        assert gate.snapshot()["active"] == 1
    gate.close()
    gate.close()
    assert gate.snapshot()["closed"] is True
    with pytest.raises(ScientificComputeCoordinatorClosed):
        gate.acquire("interactive")


def test_waiting_acquire_cancel_does_not_affect_holder():
    gate = ScientificComputeCoordinator(max_active=1, wait_poll_s=0.005)
    holder = gate.acquire("batch")
    cancelled = threading.Event()
    errors: list[BaseException] = []

    class Cancelled(Exception):
        pass

    def waiter() -> None:
        try:
            gate.acquire("interactive", check_cancelled=lambda: (_ for _ in ()).throw(Cancelled()) if cancelled.is_set() else None)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=waiter)
    thread.start()
    time.sleep(0.02)
    cancelled.set()
    thread.join(timeout=1.0)
    assert not thread.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], Cancelled)
    assert gate.snapshot()["active"] == 1
    holder.release()
    assert gate.snapshot()["active"] == 0
