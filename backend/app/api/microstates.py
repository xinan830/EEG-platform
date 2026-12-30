"""HTTP API endpoint for EEG microstate analysis."""

from __future__ import annotations

import logging
from time import perf_counter

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.api.research_analysis_request import execute_interactive_analysis
from app.models.microstates import MicrostatesAnalyzeRequest, MicrostatesAnalyzeResponse
from app.scientific.contracts.analysis_execution import (
    ResearchAnalysisCancelled,
    ResearchAnalysisExecutionControl,
)
from app.scientific.primitives import MicrostatesUnavailableError

logger = logging.getLogger("brain_platform.microstates")
router = APIRouter(prefix="/api/recordings", tags=["microstates"])


@router.post("/{recording_id}/microstates/analyze", response_model=MicrostatesAnalyzeResponse)
async def analyze_microstates(
    recording_id: str,
    payload: MicrostatesAnalyzeRequest,
    request: Request,
):
    started = perf_counter()
    try:
        control = ResearchAnalysisExecutionControl()
        result = await execute_interactive_analysis(
            request,
            control,
            lambda: request.app.state.microstates_service.analyze(
                recording_id, payload, execution_context=control,
                request_id=getattr(request.state, "request_id", None),
            ),
        )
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
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "MICROSTATES_REQUEST_CANCELLED", "微状态分析请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except MicrostatesUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "MICROSTATES_REQUEST_INVALID", str(exc))
