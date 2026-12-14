"""HTTP API endpoint for EEG microstate analysis."""

from __future__ import annotations

import logging
from time import perf_counter

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.microstates import MicrostatesAnalyzeRequest, MicrostatesAnalyzeResponse
from app.scientific.primitives import MicrostatesUnavailableError

logger = logging.getLogger("brain_platform.microstates")
router = APIRouter(prefix="/api/recordings", tags=["microstates"])


@router.post("/{recording_id}/microstates/analyze", response_model=MicrostatesAnalyzeResponse)
def analyze_microstates(
    recording_id: str,
    payload: MicrostatesAnalyzeRequest,
    request: Request,
):
    started = perf_counter()
    try:
        result = request.app.state.microstates_service.analyze(recording_id, payload)
        logger.info(
            "microstates_analyze request_id=%s recording_id=%s k=%d bandpass=%s channels=%d gev=%.3f total_ms=%.1f",
            getattr(request.state, "request_id", "unknown"),
            recording_id,
            payload.n_clusters,
            payload.bandpass,
            len(result.channels),
            result.global_gev,
            (perf_counter() - started) * 1000.0,
        )
        return result
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except MicrostatesUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "MICROSTATES_REQUEST_INVALID", str(exc))
