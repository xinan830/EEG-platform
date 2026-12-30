"""HTTP API endpoint for windowed EEG functional connectivity."""

from __future__ import annotations

import logging
from time import perf_counter

from fastapi import APIRouter, Request

from app.api.research_analysis_request import execute_interactive_analysis, execute_request_owned_analysis
from app.core.api_contract import error_response
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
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
async def compute_connectivity_window(
    recording_id: str,
    payload: ConnectivityWindowRequest,
    request: Request,
):
    started = perf_counter()
    try:
        control = ResearchAnalysisExecutionControl()
        result = await execute_interactive_analysis(
            request, control,
            lambda: request.app.state.connectivity_service.compute_window(
                recording_id, payload, execution_context=control,
                request_id=getattr(request.state, "request_id", None),
            ),
        )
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
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "ANALYSIS_CANCELLED", "功能连接请求已取消。")
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ConnectivityUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "CONNECTIVITY_REQUEST_INVALID", str(exc))


@router.post("/{recording_id}/connectivity/states", response_model=DynamicConnectivityStatesResponse)
async def compute_connectivity_states(
    recording_id: str,
    payload: DynamicConnectivityStatesRequest,
    request: Request,
):
    """Compute sliding-window connectivity states with KMeans, silhouette, ARI, and provenance."""
    control = ResearchAnalysisExecutionControl()
    try:
        return await execute_request_owned_analysis(
            request, control,
            lambda: request.app.state.dynamic_connectivity_service.compute_states(
                recording_id, payload,
                request_id=getattr(request.state, "request_id", None),
                check_cancelled=control.check_cancelled,
            ),
        )
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "DYNAMIC_CONNECTIVITY_CANCELLED", "动态连接请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ConnectivityUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except ValueError as exc:
        return error_response(request, 422, "DYNAMIC_CONNECTIVITY_REQUEST_INVALID", str(exc))
