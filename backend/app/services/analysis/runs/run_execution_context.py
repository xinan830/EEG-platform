"""Cooperative controls shared by the queue and dynamic algorithm modules."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import threading
import time
from typing import Any


class RunCancelledError(RuntimeError):
    """Raised when a dynamic run observes cancellation between windows."""


class RunExecutionContext:
    def __init__(self, is_cancel_requested: Callable[[], bool], report_progress: Callable[[int], None], total: int | None,
                 cached_window_provider: Callable[..., Any] | None = None,
                 compute_coordinator: Any | None = None,
                 *,
                 fast_is_cancelled: Callable[[], bool] | None = None,
                 cancel_poll_interval_s: float = 0.1,
                 progress_interval_s: float = 0.25):
        self._is_cancel_requested = is_cancel_requested
        self._fast_is_cancelled = fast_is_cancelled
        self._cancel_poll_interval_s = max(0.0, float(cancel_poll_interval_s))
        self._progress_interval_s = max(0.0, float(progress_interval_s))
        self._last_cancel_poll = 0.0
        self._last_progress_report = 0.0
        self._lock = threading.RLock()
        self._report_progress = report_progress
        self.total = total
        self.completed = 0
        self._cached_window_provider = cached_window_provider
        self.reused_window_count = 0
        self._compute_coordinator = compute_coordinator
        self._compute_leases: dict[int, Any] = {}
        self.window_parallelism = int(getattr(compute_coordinator, "max_active", 1))
        self._welch_segment_cache: Any | None = None

    @property
    def welch_segment_cache(self) -> Any:
        with self._lock:
            if self._welch_segment_cache is None:
                from app.scientific.primitives import WelchSegmentCache

                self._welch_segment_cache = WelchSegmentCache()
            return self._welch_segment_cache

    @property
    def cache_miss_reasons(self) -> dict[str, int]:
        value = getattr(self._cached_window_provider, "cache_miss_reasons", {})
        return dict(value) if isinstance(value, dict) else {}

    def cached_window(self, start_sample: int, end_sample: int, *, acquire_on_miss: bool = True) -> Any | None:
        if self._cached_window_provider is None:
            return None
        # A full window normally holds the batch lease from ``window_started``
        # until ``window_completed``.  Cache reuse is different: the provider
        # may wait for an interactive producer to finish, and that producer
        # needs the shared compute slot.  Never hold the batch lease while
        # waiting on persisted on-demand work.
        self._release_compute_lease()
        result = self._cached_window_provider(
            start_sample, end_sample, check_cancelled=self.check_cancelled,
        )
        if result is not None:
            with self._lock:
                self.reused_window_count += 1
        elif acquire_on_miss:
            # A miss falls back to the full numerical path.  Re-acquire only
            # for that path; a verified cache hit remains lease-free.
            self.check_cancelled()
            if self._compute_coordinator is not None:
                self._acquire_compute_lease(threading.get_ident())
        return result

    def check_cancelled(self, *, force: bool = False) -> None:
        if self._fast_is_cancelled is not None and self._fast_is_cancelled():
            raise RunCancelledError("分析已取消")
        now = time.monotonic()
        with self._lock:
            if not force and self._last_cancel_poll > 0.0 and (now - self._last_cancel_poll) < self._cancel_poll_interval_s:
                return
            self._last_cancel_poll = now
        if self._is_cancel_requested():
            raise RunCancelledError("分析已取消")

    def window_started(self) -> None:
        self.check_cancelled()
        if self._compute_coordinator is not None:
            self._acquire_compute_lease(threading.get_ident())

    def window_completed(self) -> None:
        try:
            with self._lock:
                self.completed += 1
                completed = self.completed
                now = time.monotonic()
                is_boundary = completed <= 1 or (self.total is not None and completed >= self.total)
                report = is_boundary or (now - self._last_progress_report) >= self._progress_interval_s
                if report:
                    self._last_progress_report = now
            if report:
                self._report_progress(completed)
            self.check_cancelled()
        finally:
            self._release_compute_lease()

    def advance_completed(self, delta: int) -> None:
        if delta <= 0:
            return
        with self._lock:
            self.completed += int(delta)
            completed = self.completed
            now = time.monotonic()
            is_boundary = completed <= 1 or (self.total is not None and completed >= self.total)
            report = is_boundary or (now - self._last_progress_report) >= self._progress_interval_s
            if report:
                self._last_progress_report = now
        if report:
            self._report_progress(completed)
        self.check_cancelled()

    @contextmanager
    def batch_chunk_lease(self) -> Iterator[None]:
        self.check_cancelled()
        lease = self._compute_coordinator.acquire("batch", self.check_cancelled) if self._compute_coordinator is not None else None
        try:
            yield
        finally:
            if lease is not None:
                lease.release()

    def window_failed_or_cancelled(self) -> None:
        self._release_compute_lease()

    def close(self) -> None:
        """Release a lease and any Run-scoped segment cache if present."""
        with self._lock:
            cache = self._welch_segment_cache
            self._welch_segment_cache = None
            leases = list(self._compute_leases.values())
            self._compute_leases.clear()
        if cache is not None:
            cache.clear()
        for lease in leases:
            lease.release()

    def _release_compute_lease(self) -> None:
        with self._lock:
            lease = self._compute_leases.pop(threading.get_ident(), None)
        if lease is not None:
            lease.release()

    def _acquire_compute_lease(self, thread_id: int) -> None:
        with self._lock:
            if thread_id in self._compute_leases:
                raise RuntimeError("a full analysis window is already active")
        lease = self._compute_coordinator.acquire("batch", self.check_cancelled)
        with self._lock:
            if thread_id in self._compute_leases:
                lease.release()
                raise RuntimeError("a full analysis window is already active")
            self._compute_leases[thread_id] = lease
