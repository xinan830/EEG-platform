"""HTTP endpoints for EEG Entropy & Complexity Map analysis."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.api.research_analysis_request import execute_request_owned_analysis
from app.models.entropy import EntropyAnalyzeRequest, EntropyAnalyzeResponse
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.services.analysis.entropy_service import EntropyService, EntropyUnavailableError
from app.scientific.contracts.analysis_execution import (
    ResearchAnalysisCancelled,
    ResearchAnalysisExecutionControl,
)


router = APIRouter(prefix="/api/recordings", tags=["entropy"])


def _service(request: Request) -> EntropyService:
    return request.app.state.entropy_service


@router.post("/{recording_id}/entropy/analyze", response_model=EntropyAnalyzeResponse)
async def analyze_entropy_endpoint(
    recording_id: str,
    request: Request,
    body: EntropyAnalyzeRequest,
) -> EntropyAnalyzeResponse | object:
    """Compute normalized Permutation Entropy and Spectral Entropy map with provenance."""
    try:
        control = ResearchAnalysisExecutionControl()
        request_id = getattr(request.state, "request_id", None)
        response = await execute_request_owned_analysis(
            request,
            control,
            lambda: _service(request).analyze(
                recording_id, body, request_id=request_id, execution_context=control,
            ),
        )
        audit = getattr(request.app.state, "audit_service", None)
        if audit is not None:
            audit.record(
                "entropy.analyze",
                str(request_id or "unknown"),
                recording_id=recording_id,
                parameters={
                    "start_s": response.start_s,
                    "end_s": response.end_s,
                    "channels": len(response.channel_names),
                    "algorithm_version": response.algorithm_version,
                },
            )
        return response
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "ENTROPY_REQUEST_CANCELLED", "熵值分析请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在。")
    except EntropyUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "ENTROPY_REQUEST_INVALID", str(exc))
