"""Cooperative cancellation crossing PAC HTTP, preparation and scientific workers."""

from concurrent.futures import CancelledError
from app.scientific.contracts.analysis_execution import ResearchAnalysisExecutionControl


class PacExecutionControl(ResearchAnalysisExecutionControl):
    """One request owns cancellation; no hidden fitting or detached worker continues."""

    def __init__(self, request_id: str | None = None) -> None:
        super().__init__()
        self.request_id = request_id

    def check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise CancelledError("PAC_REQUEST_CANCELLED")

    def window_started(self) -> None:
        self.check_cancelled()

    def window_completed(self) -> None:
        self.check_cancelled()
