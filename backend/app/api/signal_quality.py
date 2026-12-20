"""FastAPI routes for EEG Signal Quality Assessment Center (Phase 2)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.research_analysis_request import execute_interactive_analysis
from app.core.api_contract import error_response
from app.models.signal_quality import SignalQualityAssessRequest, SignalQualityAssessResponse, SignalQualityDictionaryResponse
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.scientific.contracts.artifact_removal import IcaReviewError

router = APIRouter(tags=["signal-quality"])


@router.get("/api/signal-quality/dictionary")
def get_signal_quality_dictionary(
    request: Request, include_versions: bool = False,
) -> SignalQualityDictionaryResponse | list[dict[str, object]]:
    metrics = request.app.state.signal_quality_service.get_metric_dictionary()
    return SignalQualityDictionaryResponse(metrics=metrics) if include_versions else metrics


@router.post("/api/recordings/{recording_id}/signal-quality/assess", response_model=SignalQualityAssessResponse)
async def assess_signal_quality(
    recording_id: str,
    payload: SignalQualityAssessRequest,
    request: Request,
) -> SignalQualityAssessResponse:
    request_id = getattr(request.state, "request_id", None)
    control = ResearchAnalysisExecutionControl()
    try:
        return await execute_interactive_analysis(
            request,
            control,
            lambda: request.app.state.signal_quality_service.assess(
                recording_id,
                payload,
                request_id=request_id,
                check_cancelled=control.check_cancelled,
            ),
        )
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")  # type: ignore[return-value]
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))  # type: ignore[return-value]
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "ANALYSIS_CANCELLED", "质量评估已取消")  # type: ignore[return-value]
    except ValueError as exc:
        return error_response(request, 422, "SIGNAL_QUALITY_INVALID", str(exc))  # type: ignore[return-value]
