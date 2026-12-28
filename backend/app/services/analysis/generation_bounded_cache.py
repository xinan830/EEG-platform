"""Thread-safe bounded response cache with recording invalidation generations."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Hashable
from copy import deepcopy
from sys import getsizeof
from threading import RLock
from typing import Generic, TypeVar

T = TypeVar("T")


def _copy_response(value: T) -> T:
    model_copy = getattr(value, "model_copy", None)
    if callable(model_copy):
        return model_copy(deep=True)
    return deepcopy(value)


def _snapshot_bytes(value: object, limit: int) -> int:
    """Estimate retained Python heap of a JSON-like DTO, counting aliases only once."""
    seen: set[int] = set()
    size = 0

    def visit(item):
        nonlocal size
        if id(item) in seen:
            return
        seen.add(id(item))
        size += getsizeof(item)
        if size > limit:
            return
        if isinstance(item, dict):
            for key, child in item.items():
                visit(key)
                visit(child)
                if size > limit:
                    break
        elif isinstance(item, (list, tuple, set, frozenset)):
            for child in item:
                visit(child)
                if size > limit:
                    break
        elif hasattr(item, "__dict__"):
            visit(vars(item))
            visit(getattr(item, "__pydantic_fields_set__", None))
            visit(getattr(item, "__pydantic_extra__", None))

    visit(value)
    del visit  # Drop the recursive closure and its identity set immediately.
    return size


class GenerationBoundedResponseCache(Generic[T]):
    """Own LRU bounds, defensive copies, and stale-computation write protection."""

    def __init__(self, max_entries: int, *, max_bytes: int = 16 * 1024 * 1024) -> None:
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = max(1, int(max_bytes))
        self._bytes = 0
        self._lock = RLock()
        self._generation = 0
        self._entries: OrderedDict[Hashable, tuple[str, T, int]] = OrderedDict()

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
            self._bytes = 0

    def invalidate_recording(self, recording_id: str) -> int:
        with self._lock:
            self._generation += 1
            keys = [
                key for key, (entry_recording_id, _, _) in self._entries.items()
                if entry_recording_id == recording_id
            ]
            for key in keys:
                self._bytes -= self._entries.pop(key)[2]
            return len(keys)

    def get(self, key: Hashable, expected_generation: int) -> T | None:
        with self._lock:
            if expected_generation != self._generation:
                return None
            entry = self._entries.get(key)
            if entry is None:
                return None
            self._entries.move_to_end(key)
        result = _copy_response(entry[1])
        with self._lock:
            return result if expected_generation == self._generation else None

    def publish_response(self, key: Hashable, recording_id: str, generation: int, response: T,
                         control=None) -> bool:
        """Copy outside cancellation locks, then atomically admit the snapshot."""
        check = getattr(control, "check_cancelled", lambda: None)
        check()
        if generation != self.snapshot_generation():
            return False
        snapshot = self.copy_value(response)
        check()

        def commit():
            return self.put_snapshot_if_current(key, recording_id, generation, snapshot)

        publish = getattr(control, "publish_if_active", None)
        return publish(commit) if publish else commit()

    def put_if_current(self, key: Hashable, recording_id: str, expected_generation: int, value: T) -> bool:
        if expected_generation != self.snapshot_generation():
            return False
        return self.put_snapshot_if_current(key, recording_id, expected_generation, _copy_response(value))

    def put_snapshot_if_current(self, key: Hashable, recording_id: str, expected_generation: int, snapshot: T) -> bool:
        """Publish a detached snapshot; never displace other entries for an oversized result."""
        size = _snapshot_bytes((key, recording_id, snapshot), self._max_bytes)
        with self._lock:
            if expected_generation != self._generation:
                return False
            previous = self._entries.pop(key, None)
            if previous is not None:
                self._bytes -= previous[2]
            if size > self._max_bytes:
                return False
            self._entries[key] = (recording_id, snapshot, size)
            self._bytes += size
            while len(self._entries) > self._max_entries or self._bytes > self._max_bytes:
                _, (_, _, removed) = self._entries.popitem(last=False)
                self._bytes -= removed
            return True

    @property
    def estimated_bytes(self) -> int:
        with self._lock:
            return self._bytes

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
