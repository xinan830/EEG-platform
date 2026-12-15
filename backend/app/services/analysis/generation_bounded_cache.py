"""Thread-safe bounded response cache with recording invalidation generations."""

from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from threading import RLock
from typing import Generic, TypeVar

T = TypeVar("T")


def _copy_response(value: T) -> T:
    model_copy = getattr(value, "model_copy", None)
    if callable(model_copy):
        return model_copy(deep=True)
    return deepcopy(value)


class GenerationBoundedResponseCache(Generic[T]):
    """Own LRU bounds, defensive copies, and stale-computation write protection."""

    def __init__(self, max_entries: int) -> None:
        self._max_entries = max(4, int(max_entries))
        self._lock = RLock()
        self._generation = 0
        self._entries: OrderedDict[str, tuple[str, T]] = OrderedDict()

    def snapshot_generation(self) -> int:
        with self._lock:
            return self._generation

    @staticmethod
    def copy_value(value: T) -> T:
        """Create a detached response snapshot before an optional cancellation check."""
        return _copy_response(value)

    def clear(self) -> None:
        with self._lock:
            self._generation += 1
            self._entries.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        with self._lock:
            self._generation += 1
            keys = [
                key for key, (entry_recording_id, _) in self._entries.items()
                if entry_recording_id == recording_id
            ]
            for key in keys:
                self._entries.pop(key, None)
            return len(keys)

    def get(self, key: str, expected_generation: int) -> T | None:
        with self._lock:
            if expected_generation != self._generation:
                return None
            entry = self._entries.get(key)
            if entry is None:
                return None
            self._entries.move_to_end(key)
            return _copy_response(entry[1])

    def put_if_current(self, key: str, recording_id: str, expected_generation: int, value: T) -> bool:
        with self._lock:
            if expected_generation != self._generation:
                return False
            self._store(key, recording_id, _copy_response(value))
            return True

    def put_snapshot_if_current(self, key: str, recording_id: str, expected_generation: int, snapshot: T) -> bool:
        """Publish an already detached snapshot after caller-specific cancellation checks."""
        with self._lock:
            if expected_generation != self._generation:
                return False
            self._store(key, recording_id, snapshot)
            return True

    def _store(self, key: str, recording_id: str, value: T) -> None:
        self._entries[key] = (recording_id, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
