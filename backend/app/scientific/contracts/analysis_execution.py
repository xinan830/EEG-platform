"""Execution control contract for cooperative scientific request cancellation."""

from __future__ import annotations

from threading import Event, RLock
from typing import Callable, TypeVar

T = TypeVar("T")


class ResearchAnalysisCancelled(RuntimeError):
    """Raised at a safe scientific boundary after request ownership ends."""


class ResearchAnalysisExecutionControl:
    """Thread-safe cancellation context usable by preprocessing and primitives."""

    def __init__(self) -> None:
        self._cancelled = Event()
        self._publication_lock = RLock()

    def cancel(self) -> None:
        with self._publication_lock:
            self._cancelled.set()

    def check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise ResearchAnalysisCancelled("RESEARCH_ANALYSIS_REQUEST_CANCELLED")

    def publish_if_active(self, publish: Callable[[], T]) -> T:
        """Linearize cancellation against a short result-publication action."""
        with self._publication_lock:
            self.check_cancelled()
            return publish()
