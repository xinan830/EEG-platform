"""Thread-safe bounded LRU + single-flight cache for prepared bounded EEG windows."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import CancelledError, Future, TimeoutError
from threading import RLock
from typing import Any, Callable

from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec
from app.services.preprocessing.bounded_window_preprocessing import PreparedWindow
from app.services.recordings.recording_access import RecordingAccessSession


class _LeaderCancelled(Exception):
    """Internal signal allowing coalesced waiters to retry when a leader was cancelled."""


class BoundedWindowCache:
    """Own bounded window entries, in-flight coalescing, eviction, and generation epochs."""

    def __init__(self, max_entries: int = 8, max_bytes: int = 32 * 1024 * 1024) -> None:
        if max_entries < 1 or max_bytes < 1:
            raise ValueError("离线窗口预处理缓存容量必须大于零")
        self._max_entries = int(max_entries)
        self._max_bytes = int(max_bytes)
        self._entries: OrderedDict[tuple, PreparedWindow] = OrderedDict()
        self._inflight: dict[tuple, Future[PreparedWindow]] = {}
        self._global_epoch = 0
        self._recording_epochs: dict[str, int] = {}
        self._lock = RLock()
        self._hits = 0
        self._misses = 0
        self._coalesced = 0

    @staticmethod
    def make_key(
        session: RecordingAccessSession,
        *,
        start_sample: int,
        end_sample: int,
        channels: list[str] | None,
        spec: OfflinePreprocessingSpec,
        context_s: float,
        algorithm_version: str,
    ) -> tuple | None:
        identity = getattr(session, "identity", None)
        recording_id = getattr(identity, "recording_id", None)
        source_sha256 = getattr(identity, "source_sha256", None)
        import_version = getattr(identity, "import_version", None)
        signal_view_sha256 = getattr(identity, "signal_view_sha256", None)
        if not recording_id or not source_sha256:
            return None
        lookup = {name.casefold(): name for name in session.channel_names}
        try:
            canonical = tuple(
                session.channel_names if channels is None else (lookup[name.casefold()] for name in channels)
            )
        except KeyError:
            return None
        return (
            str(recording_id),
            str(source_sha256),
            str(import_version or ""),
            str(signal_view_sha256 or ""),
            int(start_sample),
            int(end_sample),
            canonical,
            round(float(session.sampling_rate_hz), 6),
            spec.fingerprint(),
            round(float(context_s), 6),
            str(algorithm_version),
        )

    def get_or_create(
        self,
        key: tuple,
        factory: Callable[[], PreparedWindow],
        *,
        execution_context: Any = None,
    ) -> PreparedWindow:
        recording_id = key[0]
        check_cancelled = execution_context.check_cancelled if execution_context is not None else None
        while True:
            if check_cancelled is not None:
                check_cancelled()
            leader = False
            future: Future[PreparedWindow] | None = None
            start_global_epoch = 0
            start_recording_epoch = 0
            with self._lock:
                cached = self._entries.get(key)
                if cached is not None:
                    self._entries.move_to_end(key)
                    self._hits += 1
                    return cached
                existing = self._inflight.get(key)
                if existing is not None:
                    self._coalesced += 1
                    future = existing
                else:
                    future = Future()
                    self._inflight[key] = future
                    self._misses += 1
                    start_global_epoch = self._global_epoch
                    start_recording_epoch = self._recording_epochs.get(recording_id, 0)
                    leader = True

            if not leader:
                try:
                    result = self._wait(future, check_cancelled)
                except _LeaderCancelled:
                    continue
                if check_cancelled is not None:
                    check_cancelled()
                return result

            try:
                prepared = factory()
                if check_cancelled is not None:
                    check_cancelled()
            except BaseException as exc:
                cancelled = isinstance(exc, CancelledError)
                if check_cancelled is not None:
                    try:
                        check_cancelled()
                    except Exception:
                        cancelled = True
                with self._lock:
                    if self._inflight.get(key) is future:
                        self._inflight.pop(key, None)
                future.set_exception(_LeaderCancelled() if cancelled else exc)
                raise

            with self._lock:
                if self._inflight.get(key) is future:
                    self._inflight.pop(key, None)
                if (
                    self._global_epoch == start_global_epoch
                    and self._recording_epochs.get(recording_id, 0) == start_recording_epoch
                ):
                    self._entries[key] = prepared
                    self._entries.move_to_end(key)
                    while (
                        len(self._entries) > self._max_entries
                        or sum(item.data.nbytes for item in self._entries.values()) > self._max_bytes
                    ):
                        self._entries.popitem(last=False)
            future.set_result(prepared)
            return prepared

    @staticmethod
    def _wait(future: Future[PreparedWindow], check_cancelled: Callable[[], None] | None) -> PreparedWindow:
        if check_cancelled is None:
            return future.result()
        while True:
            check_cancelled()
            try:
                return future.result(timeout=0.05)
            except TimeoutError:
                if future.done():
                    return future.result()

    def invalidate_recording(self, recording_id: str) -> int:
        with self._lock:
            self._recording_epochs[recording_id] = self._recording_epochs.get(recording_id, 0) + 1
            removed = [key for key in self._entries if key[0] == recording_id]
            for key in removed:
                self._entries.pop(key, None)
            for key in [k for k in self._inflight if k[0] == recording_id]:
                self._inflight.pop(key, None)
            return len(removed)

    def clear(self) -> None:
        with self._lock:
            self._global_epoch += 1
            self._entries.clear()
            self._inflight.clear()

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "hits": self._hits,
                "misses": self._misses,
                "coalesced": self._coalesced,
                "entries": len(self._entries),
            }
