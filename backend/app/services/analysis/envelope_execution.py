"""Cancellation and per-operation batch admission for envelope analyses."""

from contextlib import contextmanager
from collections.abc import Iterator
from typing import Any, Callable


class EnvelopeAnalysisExecutionControl:
    """Cooperative cancellation hook passed to preprocessing and envelope workers."""

    def __init__(self, check_cancelled: Callable[[], None], request_id: str | None = None,
                 compute_coordinator: Any | None = None) -> None:
        self.request_id = request_id
        self._check_cancelled = check_cancelled
        self._coordinator = compute_coordinator

    @contextmanager
    def batch_chunk_lease(self) -> Iterator[None]:
        """Release admission between native operations without changing signal boundaries."""
        self.check_cancelled()
        lease = self._coordinator.acquire("batch", self.check_cancelled) if self._coordinator is not None else None
        try:
            yield
        finally:
            if lease is not None:
                lease.release()
        self.check_cancelled()

    def check_cancelled(self) -> None:
        self._check_cancelled()

    def window_started(self) -> None:
        self._check_cancelled()

    def window_completed(self) -> None:
        self._check_cancelled()
