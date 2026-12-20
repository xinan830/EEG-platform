"""Per-process cooperative cancellation for durable research batch jobs."""

from contextlib import contextmanager, nullcontext
from threading import Lock

from app.scientific.contracts.analysis_execution import ResearchAnalysisExecutionControl
from .scientific_compute_coordinator import ScientificComputeCoordinator


class BatchWorkers:
    def __init__(self, coordinator: ScientificComputeCoordinator | None):
        self._coordinator = coordinator
        self._controls: dict[str, set[ResearchAnalysisExecutionControl]] = {}
        self._lock = Lock()

    @contextmanager
    def register(self, batch_id: str):
        # Register before the SQL claim. Cancel commits first, then signals all live workers.
        control = ResearchAnalysisExecutionControl()
        with self._lock:
            self._controls.setdefault(batch_id, set()).add(control)
        try:
            yield control
        finally:
            with self._lock:
                active = self._controls[batch_id]
                active.remove(control)
                if not active:
                    del self._controls[batch_id]

    def cancel(self, batch_id: str) -> None:
        with self._lock:
            active = tuple(self._controls.get(batch_id, ()))
        for control in active:
            control.cancel()

    def admit(self, check):
        return self._coordinator.acquire("batch", check) if self._coordinator is not None else nullcontext()
