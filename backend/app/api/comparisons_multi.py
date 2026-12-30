"""FastAPI routes for multi-window & cross-recording comparison (G3)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.api.domain_errors import comparison_domain_error_response
from app.api.research_analysis_request import execute_request_owned_analysis
from app.core.api_contract import error_response
from app.models.comparison_multi import (
    IdentityCorrectionRequest,
    IdentityCorrectionResponse,
    MultiWindowComparisonComputeRequest,
    MultiWindowComparisonPreviewRequest,
    MultiWindowComparisonResponse,
)
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.services.analysis.comparison_errors import ComparisonDomainError

router = APIRouter(prefix="/api/analysis/comparisons", tags=["analysis-comparisons-multi"])


@router.post("/identity-corrections", response_model=IdentityCorrectionResponse)
def record_identity_correction(payload: IdentityCorrectionRequest, request: Request) -> IdentityCorrectionResponse:
    try:
        return request.app.state.multi_comparison_service.record_identity_correction(payload)
    except ComparisonDomainError as exc:
        return comparison_domain_error_response(request, exc)  # type: ignore[return-value]
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")  # type: ignore[return-value]


@router.post("/multi-window/preview", response_model=MultiWindowComparisonResponse)
def preview_multi_window(payload: MultiWindowComparisonPreviewRequest, request: Request) -> MultiWindowComparisonResponse:
    try:
        return request.app.state.multi_comparison_service.preview(payload)
    except ComparisonDomainError as exc:
        return comparison_domain_error_response(request, exc)  # type: ignore[return-value]
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")  # type: ignore[return-value]


@router.post("/multi-window/compute", response_model=MultiWindowComparisonResponse)
async def compute_multi_window(payload: MultiWindowComparisonComputeRequest, request: Request) -> MultiWindowComparisonResponse:
    control = ResearchAnalysisExecutionControl()
    try:
        return await execute_request_owned_analysis(
            request,
            control,
            lambda: request.app.state.multi_comparison_service.compute(payload, check_cancelled=control.check_cancelled),
        )
    except ComparisonDomainError as exc:
        return comparison_domain_error_response(request, exc)  # type: ignore[return-value]
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")  # type: ignore[return-value]
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "ANALYSIS_CANCELLED", "多窗对比计算已取消")  # type: ignore[return-value]
