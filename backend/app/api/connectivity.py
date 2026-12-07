"""HTTP API endpoint for windowed EEG functional connectivity."""

from __future__ import annotations

import logging
from time import perf_counter

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.connectivity import ConnectivityWindowRequest, ConnectivityWindowResponse
from app.scientific.primitives.connectivity import ConnectivityUnavailableError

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
