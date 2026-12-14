"""Cooperative cancellation crossing PAC HTTP, preparation and scientific workers."""

from concurrent.futures import CancelledError
from threading import Event


class PacExecutionControl:
    """One request owns cancellation; no hidden fitting or detached worker continues."""

    def __init__(self, request_id: str | None = None) -> None:
        self.request_id = request_id
        self._cancelled = Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise CancelledError("PAC_REQUEST_CANCELLED")

    def window_started(self) -> None:
        self.check_cancelled()

    def window_completed(self) -> None:
        self.check_cancelled()
