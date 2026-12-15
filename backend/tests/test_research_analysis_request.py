from __future__ import annotations

import asyncio
from threading import Event
import time

import pytest

from app.api.research_analysis_request import execute_request_owned_analysis
from app.scientific.contracts.analysis_execution import (
    ResearchAnalysisCancelled,
    ResearchAnalysisExecutionControl,
)


class DisconnectingRequest:
    def __init__(self, started: Event) -> None:
        self.started = started

    async def is_disconnected(self) -> bool:
        await asyncio.sleep(0.005)
        return self.started.is_set()


def test_disconnect_cancels_and_joins_request_owned_worker():
    control = ResearchAnalysisExecutionControl()
    started = Event()
    finished = Event()

    def operation() -> None:
        started.set()
        try:
            while True:
                control.check_cancelled()
                # Keep the worker alive long enough to verify the API joins it.
                time.sleep(0.002)
        finally:
            finished.set()

    with pytest.raises(ResearchAnalysisCancelled):
        asyncio.run(
            execute_request_owned_analysis(DisconnectingRequest(started), control, operation)
        )

    assert finished.is_set()
