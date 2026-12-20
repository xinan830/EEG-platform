"""Shared HTTP disconnect monitoring for request-owned scientific workers."""

from __future__ import annotations

import asyncio
from concurrent.futures import CancelledError as WorkerCancelled
from typing import Callable, Protocol, TypeVar

from fastapi import Request

from app.scientific.contracts.analysis_execution import (
    ResearchAnalysisCancelled,
    ResearchAnalysisExecutionControl,
)

T = TypeVar("T")


class _RequestControl(Protocol):
    def cancel(self) -> None: ...
    def check_cancelled(self) -> None: ...


async def _join_worker(worker: asyncio.Task) -> None:
    # Repeated task.cancel() must not release request ownership of a live thread.
    interrupted = None
    while not worker.done():
        try:
            await asyncio.wait({worker})
        except asyncio.CancelledError as exc:
            interrupted = exc
    if not worker.cancelled():
        worker.exception()  # Retrieve any late failure without masking the original error.
    if interrupted is not None:
        raise interrupted


async def execute_request_owned_analysis(
    request: Request,
    control: _RequestControl,
    operation: Callable[[], T],
) -> T:
    """Run sync science off-loop and join it after disconnect or task cancellation."""
    def compute() -> T:
        try:
            control.check_cancelled()
            return operation()
        except WorkerCancelled as exc:
            # Translate before asyncio converts a worker signal to task cancellation.
            raise ResearchAnalysisCancelled(str(exc)) from exc

    worker = asyncio.create_task(asyncio.to_thread(compute))
    try:
        while not worker.done():
            await asyncio.wait({worker}, timeout=0.05)
            if await request.is_disconnected():
                raise ResearchAnalysisCancelled("RESEARCH_ANALYSIS_REQUEST_CANCELLED")
    except BaseException:
        control.cancel()
        await _join_worker(worker)
        raise
    return worker.result()


async def execute_interactive_analysis(
    request: Request, control: ResearchAnalysisExecutionControl, operation: Callable[[], T],
) -> T:
    """For leaf analyses only. Composite jobs acquire separately for each metric."""
    gate = getattr(request.app.state, "scientific_compute_coordinator", None)

    def admitted() -> T:
        control.check_cancelled()
        if gate is None:
            return operation()
        with gate.acquire("interactive", control.check_cancelled):
            control.check_cancelled()
            result = operation()
            control.check_cancelled()
            return result

    return await execute_request_owned_analysis(request, control, admitted)
