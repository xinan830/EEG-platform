"""Shared HTTP disconnect monitoring for request-owned scientific workers."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Callable, TypeVar

from fastapi import Request

from app.scientific.contracts.analysis_execution import (
    ResearchAnalysisExecutionControl,
)

T = TypeVar("T")


async def execute_request_owned_analysis(
    request: Request,
    control: ResearchAnalysisExecutionControl,
    operation: Callable[[], T],
) -> T:
    """Run sync science off-loop and join it after disconnect or task cancellation."""
    worker = asyncio.create_task(asyncio.to_thread(operation))
    try:
        while not worker.done():
            await asyncio.wait({worker}, timeout=0.05)
            if await request.is_disconnected():
                control.cancel()
                with suppress(Exception):
                    await asyncio.shield(worker)
                control.check_cancelled()
        return await worker
    except asyncio.CancelledError:
        control.cancel()
        if not worker.done():
            with suppress(Exception):
                await asyncio.shield(worker)
        raise
    finally:
        if not worker.done():
            control.cancel()
            with suppress(Exception):
                await asyncio.shield(worker)
