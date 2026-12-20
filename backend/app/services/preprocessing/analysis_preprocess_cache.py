"""Bounded in-process cache for continuous offline preprocessing results."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import CancelledError, Future, TimeoutError
from dataclasses import dataclass
from threading import RLock
from typing import Any, Callable, TYPE_CHECKING

import numpy as np

from app.services.preprocessing.prepared_source_contract import PreparedSourceContract

if TYPE_CHECKING:
    from app.scientific.artifact_segments import ArtifactSegmentReport
    from app.services.recordings.recording_access import RecordingSourceIdentity


@dataclass(frozen=True)
class PreprocessedRecording:
    data: np.ndarray
    sfreq: float
    channel_names: tuple[str, ...]
    owner: Any = None
    contract: PreparedSourceContract | None = None
    artifact_intervals: tuple[Any, ...] = ()
    artifact_removal_evidence: dict[str, object] | None = None
    artifact_report: ArtifactSegmentReport | None = None
    source_identity: RecordingSourceIdentity | None = None
    raw_valid_rows_sha256: str | None = None


@dataclass(frozen=True)
class PreparedSourceCacheLookup:
    value: PreprocessedRecording | None
    miss_reason: str | None = None

    @property
    def hit(self) -> bool:
        return self.value is not None


class _PreparationOwnerCancelled(RuntimeError):
    """The owner stopped; live waiters may elect a new preparation owner."""


class AnalysisPreprocessCache:
    """Small LRU cache publishing read-only prepared samples."""

    def __init__(self, max_entries: int = 2, max_resident_bytes: int = 128 * 1024 * 1024):
        if max_entries < 1 or max_resident_bytes < 1:
            raise ValueError("分析预处理缓存容量必须大于零")
        self.max_entries = int(max_entries)
        self.max_resident_bytes = int(max_resident_bytes)
        self._entries: OrderedDict[tuple[str, str], PreprocessedRecording] = OrderedDict()
        self._inflight: dict[tuple[str, str], Future[PreprocessedRecording]] = {}
        self._lock = RLock()
        self._derived: dict[tuple[str, str], dict[type, Any]] = {}

    def derived_cache(self, source: np.ndarray, cache_type: type) -> Any:
        """Only resident, immutable sources can own derived work. Never pin an evicted array."""
        with self._lock:
            for key, entry in self._entries.items():
                if entry.data is source and not source.flags.writeable:
                    caches = self._derived.setdefault(key, {})
                    if cache_type not in caches:
                        caches[cache_type] = cache_type()
                    return caches[cache_type]
        return None

    def get(self, recording_id: str, algorithm_version: str,
            expected_contract: PreparedSourceContract | None = None) -> PreprocessedRecording | None:
        return self.lookup(recording_id, algorithm_version, expected_contract).value

    def lookup(self, recording_id: str, algorithm_version: str,
               expected_contract: PreparedSourceContract | None = None) -> PreparedSourceCacheLookup:
        key = (recording_id, algorithm_version)
        with self._lock:
            value = self._entries.get(key)
            if value is None:
                return PreparedSourceCacheLookup(None, "not_cached")
            if expected_contract is not None and value.contract is None:
                # A hash collision or stale in-process entry must be treated as
                # a miss, never as permission to reuse an unverifiable source.
                return PreparedSourceCacheLookup(None, "contract_unavailable")
            if expected_contract is not None and not value.contract.matches(expected_contract):
                return PreparedSourceCacheLookup(None, "contract_mismatch")
            self._entries.move_to_end(key)
            return PreparedSourceCacheLookup(value)

    def put(self, recording_id: str, algorithm_version: str, value: PreprocessedRecording) -> None:
        key = (recording_id, algorithm_version)
        value.data.flags.writeable = False
        with self._lock:
            self._derived.pop(key, None)
            if not isinstance(value.data, np.memmap) and value.data.nbytes > self.max_resident_bytes:
                # A non-admissible source must not evict unrelated reusable recordings.
                self._entries.pop(key, None)
                return
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries or sum(
                item.data.nbytes for item in self._entries.values() if not isinstance(item.data, np.memmap)
            ) > self.max_resident_bytes:
                evicted, _ = self._entries.popitem(last=False)
                self._derived.pop(evicted, None)

    def get_or_create(
        self,
        recording_id: str,
        algorithm_version: str,
        factory: Callable[[], PreprocessedRecording],
        expected_contract: PreparedSourceContract | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> PreprocessedRecording:
        """Return a cached source while coalescing concurrent cold starts.

        The factory runs outside the cache lock. Only the first caller performs
        the expensive read/filter/map operation; concurrent callers wait for
        that same result instead of starting duplicate preprocessing work.
        """
        key = (recording_id, algorithm_version)
        while True:
            check_cancelled()
            with self._lock:
                lookup = self.lookup(recording_id, algorithm_version, expected_contract)
                if lookup.hit:
                    return lookup.value  # type: ignore[return-value]
                pending = self._inflight.get(key)
                owner = pending is None
                if owner:
                    pending = Future()
                    self._inflight[key] = pending

            if owner:
                return self._create_prepared(key, pending, factory, check_cancelled)
            try:
                value = self._wait_for_prepared(pending, check_cancelled)
            except _PreparationOwnerCancelled:
                # Cancellation belongs to the owner's request, not this waiter.
                # The old flight has already been detached before notification.
                continue
            check_cancelled()
            if expected_contract is not None and (
                value.contract is None or not value.contract.matches(expected_contract)
            ):
                # In-flight values must satisfy the same identity check as hits.
                continue
            return value

    @staticmethod
    def _wait_for_prepared(
        pending: Future[PreprocessedRecording], check_cancelled: Callable[[], None],
    ) -> PreprocessedRecording:
        while True:
            check_cancelled()
            try:
                return pending.result(timeout=0.05)
            except TimeoutError:
                if pending.done():
                    return pending.result()

    def _create_prepared(
        self, key: tuple[str, str], pending: Future[PreprocessedRecording],
        factory: Callable[[], PreprocessedRecording], check_cancelled: Callable[[], None],
    ) -> PreprocessedRecording:
        try:
            value = factory()
            check_cancelled()
            value.data.flags.writeable = False
            with self._lock:
                if self._inflight.get(key) is pending:
                    self.put(*key, value)
                    self._inflight.pop(key, None)
            pending.set_result(value)
            return value
        except BaseException as error:
            owner_cancelled = isinstance(error, CancelledError)
            try:
                check_cancelled()
            except BaseException:
                # ExecutionControl implementations use different cancellation
                # exceptions. Consult the owner rather than importing consumers.
                owner_cancelled = True
            with self._lock:
                if self._inflight.get(key) is pending:
                    self._inflight.pop(key, None)
            pending.set_exception(_PreparationOwnerCancelled() if owner_cancelled else error)
            # The owner re-raises below; mark the Future's exception as
            # retrieved so a failed cold start with no waiters is not logged as
            # an unhandled Future exception during cleanup.
            pending.exception()
            raise
        finally:
            with self._lock:
                if self._inflight.get(key) is pending:
                    self._inflight.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._derived.clear()
            # Detach old work so it cannot repopulate the cleared cache.
            self._inflight.clear()

    def clear_recording(self, recording_id: str) -> None:
        with self._lock:
            for key in [key for key in self._entries if key[0] == recording_id]:
                self._entries.pop(key, None)
                self._derived.pop(key, None)
            # Existing consumers can finish, but new requests must not join old work.
            for key in [key for key in self._inflight if key[0] == recording_id]:
                self._inflight.pop(key, None)
