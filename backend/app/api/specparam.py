"""HTTP API endpoint for FOOOF / specparam spectral decomposition."""

from __future__ import annotations

import logging
from time import perf_counter

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.specparam_panel import SpecparamAnalyzeRequest, SpecparamAnalyzeResponse
from app.scientific.primitives.specparam_decompose import SpecparamUnavailableError

logger = logging.getLogger("brain_platform.specparam")
router = APIRouter(prefix="/api/recordings", tags=["specparam"])


@router.post("/{recording_id}/specparam/analyze", response_model=SpecparamAnalyzeResponse)
def analyze_specparam(
    recording_id: str,
    payload: SpecparamAnalyzeRequest,
    request: Request,
):
    started = perf_counter()
    try:
        result = request.app.state.specparam_service.analyze(
            recording_id,
            payload,
            request_id=getattr(request.state, "request_id", "unknown"),
        )
        logger.info(
            "specparam_analyze request_id=%s recording_id=%s mode=%s channels=%d freq=[%.1f,%.1f] total_ms=%.1f",
            getattr(request.state, "request_id", "unknown"),
            recording_id,
            payload.aperiodic_mode,
            len(result.channels),
            result.freq_min_hz,
            result.freq_max_hz,
            (perf_counter() - started) * 1000.0,
        )
        return result
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SpecparamUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "SPECPARAM_REQUEST_INVALID", str(exc))
