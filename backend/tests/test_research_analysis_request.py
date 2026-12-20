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


def test_disconnect_while_queued_never_starts_interactive_work():
    from types import SimpleNamespace
    from app.api.research_analysis_request import execute_interactive_analysis
    from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator

    gate = ScientificComputeCoordinator(wait_poll_s=0.005)
    request = DisconnectingRequest(Event())
    request.app = SimpleNamespace(state=SimpleNamespace(scientific_compute_coordinator=gate))

    async def disconnected():
        return gate.snapshot()["waiting"]["interactive"] == 1

    request.is_disconnected = disconnected
    with gate.acquire("batch"), pytest.raises(ResearchAnalysisCancelled):
        task = execute_interactive_analysis(request, ResearchAnalysisExecutionControl(), lambda: pytest.fail("ran"))
        asyncio.run(asyncio.wait_for(task, timeout=2))
    assert gate.snapshot()["waiting"]["interactive"] == 0
    assert gate.snapshot()["metrics"]["acquired"]["interactive"] == 0


def test_repeated_task_cancellation_waits_for_worker_cleanup():
    control = ResearchAnalysisExecutionControl()
    started, cleaning, release, finished = (Event() for _ in range(4))

    def compute():
        started.set()
        try:
            while not release.wait(0.002):
                control.check_cancelled()
        finally:
            cleaning.set()
            release.wait(5)
            finished.set()

    async def scenario():
        task = asyncio.create_task(execute_request_owned_analysis(
            DisconnectingRequest(Event()), control, compute,
        ))
        try:
            assert await asyncio.to_thread(started.wait, 2)
            task.cancel()
            assert await asyncio.to_thread(cleaning.wait, 2)
            for _ in range(3):
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()

    asyncio.run(scenario())


@pytest.mark.parametrize("module,endpoint,service", [
    ("connectivity", "compute_connectivity_states", "dynamic_connectivity"),
    ("gaussian_hmm", "analyze_gaussian_hmm", "gaussian_hmm"),
    ("envelope_cap", "analyze_envelope_cap", "envelope_cap"),
    ("source_localization", "analyze_source_localization", "source_localization"),
    ("source_localization", "analyze_individual_source", "source_localization"),
    ("pac", "analyze_pac_endpoint", "pac"),
])
def test_analysis_disconnect_preserves_error_contract(module, endpoint, service):
    from importlib import import_module
    import json
    from types import SimpleNamespace

    started, finished = Event(), Event()

    def analyze(*args, request_id, check_cancelled=None, execution_control=None):
        assert request_id == "test-id"
        check = check_cancelled or execution_control.check_cancelled
        started.set()
        try:
            for _ in range(1000):
                check()
                time.sleep(0.002)
            pytest.fail("disconnect did not signal worker")
        finally:
            finished.set()

    request = DisconnectingRequest(started)
    request.state = SimpleNamespace(request_id="test-id")
    stub = SimpleNamespace(analyze=analyze, compute_states=analyze)
    request.app = SimpleNamespace(state=SimpleNamespace(**{service + "_service": stub}))
    route = getattr(import_module("app.api." + module), endpoint)
    args = {"body" if service == "pac" else "payload": object()}
    response = asyncio.run(route(recording_id="r", request=request, **args))
    assert finished.is_set()
    assert response.status_code == 499
    data = json.loads(response.body)
    assert data["request_id"] == "test-id"
    assert data["code"] == ("PAC_REQUEST_CANCELLED" if service == "pac" else service.upper() + "_CANCELLED")
