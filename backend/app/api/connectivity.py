"""HTTP API endpoint for windowed EEG functional connectivity."""

from __future__ import annotations

import asyncio
from concurrent.futures import CancelledError
from contextlib import suppress
import logging
from threading import Event
from time import perf_counter

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.connectivity import ConnectivityWindowRequest, ConnectivityWindowResponse
from app.models.dynamic_connectivity import (
    DynamicConnectivityStatesRequest,
    DynamicConnectivityStatesResponse,
)
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import ConnectivityUnavailableError

logger = logging.getLogger("brain_platform.connectivity")
router = APIRouter(prefix="/api/recordings", tags=["connectivity"])


@router.post("/{recording_id}/connectivity/window", response_model=ConnectivityWindowResponse)
def compute_connectivity_window(
    recording_id: str,
    payload: ConnectivityWindowRequest,
    request: Request,
):
    started = perf_counter()
    try:
        result = request.app.state.connectivity_service.compute_window(recording_id, payload)
        logger.info(
            "connectivity_window request_id=%s recording_id=%s metric=%s band=%s channels=%d total_ms=%.1f",
            getattr(request.state, "request_id", "unknown"),
            recording_id,
            payload.metric,
            payload.band,
            len(result.channels),
            (perf_counter() - started) * 1000.0,
        )
        return result
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ConnectivityUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "CONNECTIVITY_REQUEST_INVALID", str(exc))


class _DynamicConnectivityCancelled(RuntimeError):
    pass


@router.post("/{recording_id}/connectivity/states", response_model=DynamicConnectivityStatesResponse)
async def compute_connectivity_states(
    recording_id: str,
    payload: DynamicConnectivityStatesRequest,
    request: Request,
):
    """Compute sliding-window connectivity states with KMeans, silhouette, ARI, and provenance."""
    cancel_event = Event()

    def check_cancelled() -> None:
        if cancel_event.is_set():
            raise CancelledError("DYNAMIC_CONNECTIVITY_CANCELLED")

    def compute() -> DynamicConnectivityStatesResponse:
        try:
            return request.app.state.dynamic_connectivity_service.compute_states(
                recording_id,
                payload,
                request_id=getattr(request.state, "request_id", None),
                check_cancelled=check_cancelled,
            )
        except CancelledError as exc:
            raise _DynamicConnectivityCancelled() from exc

    worker = asyncio.create_task(asyncio.to_thread(compute))
    try:
        while not worker.done():
            await asyncio.wait({worker}, timeout=0.05)
            if await request.is_disconnected():
                cancel_event.set()
                with suppress(_DynamicConnectivityCancelled):
                    await asyncio.shield(worker)
                return error_response(request, 499, "DYNAMIC_CONNECTIVITY_CANCELLED", "动态连接请求已取消。")
        return await worker
    except _DynamicConnectivityCancelled:
        return error_response(request, 499, "DYNAMIC_CONNECTIVITY_CANCELLED", "动态连接请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ConnectivityUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except ValueError as exc:
        return error_response(request, 422, "DYNAMIC_CONNECTIVITY_REQUEST_INVALID", str(exc))
    finally:
        cancel_event.set()
        if not worker.done():
            with suppress(_DynamicConnectivityCancelled):
                await asyncio.shield(worker)
