"""Channel-scoped rejection masks relative to one recording-absolute selection."""

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np


@dataclass(frozen=True)
class WindowRejections:
    shared: list[tuple[int, int]]
    by_channel: dict[str, list[tuple[int, int]]]

    @classmethod
    def resolve(cls, intervals: Iterable, channels: Sequence[str], first: int, stop: int) -> "WindowRejections":
        selected = {name.casefold() for name in channels}
        shared: list[tuple[int, int]] = []
        scoped: dict[str, list[tuple[int, int]]] = {}
        for segment in intervals:
            start = max(first, int(segment.start_sample))
            end = min(stop, int(segment.end_sample))
            if start >= end:
                continue
            relative = (start - first, end - first)
            affected = {str(c).casefold() for c in (getattr(segment, "channels", ()) or ())}
            if not affected:
                shared.append(relative)
            for name in affected & selected:
                scoped.setdefault(name, []).append(relative)
        return cls(shared, scoped)

    def common_clean_samples(self, values: np.ndarray) -> int:
        """Input coverage only; per-channel metrics keep their own quality gates."""
        clean = np.ones(len(values), dtype=bool)
        for channel in values.T:
            clean &= np.isfinite(channel)
        for intervals in (self.shared, *self.by_channel.values()):
            for start, end in intervals:
                clean[start:end] = False
        return int(np.count_nonzero(clean))
