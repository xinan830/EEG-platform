"""FastAPI routes for A/B EEG comparison preview and compute."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.research_analysis_request import execute_request_owned_analysis
from app.models.comparison import (
    ComparisonComputeRequest,
    ComparisonComputeResponse,
    ComparisonPreviewRequest,
    ComparisonPreviewResponse,
)
from app.scientific.contracts.analysis_execution import ResearchAnalysisExecutionControl

router = APIRouter(prefix="/api/analysis/comparisons", tags=["analysis-comparisons"])


@router.post("/preview", response_model=ComparisonPreviewResponse)
def preview_comparison(payload: ComparisonPreviewRequest, request: Request) -> ComparisonPreviewResponse:
    request_id = getattr(request.state, "request_id", None)
    return request.app.state.comparison_service.preview(payload, request_id=request_id)


@router.post("/compute", response_model=ComparisonComputeResponse)
async def compute_comparison(payload: ComparisonComputeRequest, request: Request) -> ComparisonComputeResponse:
    request_id = getattr(request.state, "request_id", None)
    control = ResearchAnalysisExecutionControl()
    return await execute_request_owned_analysis(
        request,
        control,
        lambda: request.app.state.comparison_service.compute(
            payload,
            request_id=request_id,
            check_cancelled=control.check_cancelled,
        ),
    )
