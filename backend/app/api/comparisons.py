"""FastAPI routes for A/B EEG comparison preview and compute."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.domain_errors import comparison_domain_error_response
from app.core.api_contract import error_response
from app.api.research_analysis_request import execute_request_owned_analysis
from app.models.comparison import (
    ComparisonComputeRequest,
    ComparisonComputeResponse,
    ComparisonPreviewRequest,
    ComparisonPreviewResponse,
)
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.services.analysis.comparison_errors import ComparisonDomainError

router = APIRouter(prefix="/api/analysis/comparisons", tags=["analysis-comparisons"])


@router.post("/preview", response_model=ComparisonPreviewResponse)
def preview_comparison(payload: ComparisonPreviewRequest, request: Request) -> ComparisonPreviewResponse:
    request_id = getattr(request.state, "request_id", None)
    try:
        return request.app.state.comparison_service.preview(payload, request_id=request_id)
    except ComparisonDomainError as exc:
        return comparison_domain_error_response(request, exc)  # type: ignore[return-value]
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")  # type: ignore[return-value]


@router.post("/compute", response_model=ComparisonComputeResponse)
async def compute_comparison(payload: ComparisonComputeRequest, request: Request) -> ComparisonComputeResponse:
    request_id = getattr(request.state, "request_id", None)
    control = ResearchAnalysisExecutionControl()
    try:
        return await execute_request_owned_analysis(
            request,
            control,
            lambda: request.app.state.comparison_service.compute(
                payload,
                request_id=request_id,
                check_cancelled=control.check_cancelled,
            ),
        )
    except ComparisonDomainError as exc:
        return comparison_domain_error_response(request, exc)  # type: ignore[return-value]
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")  # type: ignore[return-value]
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "ANALYSIS_CANCELLED", "对比计算已取消")  # type: ignore[return-value]
