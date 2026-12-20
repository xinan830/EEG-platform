"""Run-scoped LRU cache for overlapping 4 s Welch PSD segments."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, fields
from itertools import count
import weakref
import threading
from typing import Any

import numpy as np


@dataclass(frozen=True, slots=True)
class CachedAnnotatedSegment:
    psd_band: np.ndarray
    all_finite: np.ndarray
    peak_uv: np.ndarray
    amp_bad: np.ndarray
    flatline: np.ndarray
    clipping: np.ndarray
    clean: np.ndarray
    min_vals: np.ndarray
    max_vals: np.ndarray


class WelchSegmentCache:
    """Bounded per-Run cache keyed by non-recycled source token and sample offset."""

    def __init__(self, max_bytes: int = 64 * 1024 * 1024) -> None:
        self._max_bytes = max(1, int(max_bytes))
        self._lock = threading.RLock()
        self._entries: OrderedDict[tuple[Any, ...], tuple[CachedAnnotatedSegment, int]] = OrderedDict()
        self._bytes = 0
        self._freqs = OrderedDict()
        self._source_refs = OrderedDict()
        self._tokens = count()

    def pin_source(self, array: np.ndarray) -> int:
        """A recycled array address must never hit an earlier recording's segments."""
        address = id(array)
        with self._lock:
            known = self._source_refs.get(address)
            if known is not None and known[0]() is array:
                self._source_refs.move_to_end(address)
                return known[1]
            token = next(self._tokens)
            self._source_refs[address] = (weakref.ref(array), token)
            self._source_refs.move_to_end(address)
            if len(self._source_refs) > 32:
                self._source_refs.popitem(last=False)
            return token

    def get_freqs(self, sfreq: float, low_hz: float, high_hz: float, segment_samples: int) -> np.ndarray | None:
        with self._lock:
            return self._freqs.get((sfreq, low_hz, high_hz, segment_samples))

    def set_freqs(self, sfreq: float, low_hz: float, high_hz: float, segment_samples: int, freqs: np.ndarray) -> None:
        with self._lock:
            key = (sfreq, low_hz, high_hz, segment_samples)
            self._freqs[key] = freqs
            self._freqs.move_to_end(key)
            if len(self._freqs) > 16:
                self._freqs.popitem(last=False)

    def get(self, key: tuple[Any, ...]) -> CachedAnnotatedSegment | None:
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            self._entries.move_to_end(key)
            return item[0]

    def put(self, key: tuple[Any, ...], segment: CachedAnnotatedSegment) -> None:
        arrays = [getattr(segment, field.name) for field in fields(segment)]
        size = sum(array.nbytes for array in arrays)
        if size > self._max_bytes:
            return
        # A row view would otherwise retain an entire evicted FFT batch.
        segment = CachedAnnotatedSegment(*(array.copy() for array in arrays))
        with self._lock:
            existing = self._entries.pop(key, None)
            if existing is not None:
                self._bytes -= existing[1]
            while self._entries and self._bytes + size > self._max_bytes:
                _, (_, evicted_bytes) = self._entries.popitem(last=False)
                self._bytes -= evicted_bytes
            self._entries[key] = (segment, size)
            self._bytes += size

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._freqs.clear()
            self._source_refs.clear()
            self._bytes = 0
