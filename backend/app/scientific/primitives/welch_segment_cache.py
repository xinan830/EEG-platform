"""Run-scoped LRU cache for overlapping 4 s Welch PSD segments."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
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
    """Bounded per-Run cache keyed by pinned source array and sample offset."""

    def __init__(self, max_bytes: int = 64 * 1024 * 1024) -> None:
        self._max_bytes = max(1, int(max_bytes))
        self._lock = threading.RLock()
        self._entries: OrderedDict[tuple[Any, ...], tuple[CachedAnnotatedSegment, int]] = OrderedDict()
        self._bytes = 0
        self._freqs: dict[tuple[float, float, float, int], np.ndarray] = {}
        self._source_refs: dict[int, np.ndarray] = {}

    def pin_source(self, array: np.ndarray) -> int:
        source_id = id(array)
        with self._lock:
            if source_id not in self._source_refs:
                self._source_refs[source_id] = array
        return source_id

    def get_freqs(self, sfreq: float, low_hz: float, high_hz: float, segment_samples: int) -> np.ndarray | None:
        with self._lock:
            return self._freqs.get((sfreq, low_hz, high_hz, segment_samples))

    def set_freqs(self, sfreq: float, low_hz: float, high_hz: float, segment_samples: int, freqs: np.ndarray) -> None:
        with self._lock:
            self._freqs[(sfreq, low_hz, high_hz, segment_samples)] = freqs

    def get(self, key: tuple[Any, ...]) -> CachedAnnotatedSegment | None:
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            self._entries.move_to_end(key)
            return item[0]

    def put(self, key: tuple[Any, ...], segment: CachedAnnotatedSegment) -> None:
        size = (
            segment.psd_band.nbytes
            + segment.all_finite.nbytes
            + segment.peak_uv.nbytes
            + segment.amp_bad.nbytes
            + segment.flatline.nbytes
            + segment.clipping.nbytes
            + segment.clean.nbytes
            + segment.min_vals.nbytes
            + segment.max_vals.nbytes
        )
        if size > self._max_bytes:
            return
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
