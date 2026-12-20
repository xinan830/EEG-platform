"""HTTP API endpoint for exploratory band-limited EEG envelope co-activation patterns."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.research_analysis_request import execute_request_owned_analysis
from app.core.api_contract import error_response
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.models.envelope_cap import EnvelopeCapAnalyzeRequest, EnvelopeCapAnalyzeResponse
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import EnvelopeCapUnavailableError

router = APIRouter(prefix="/api/recordings", tags=["envelope-cap"])


@router.post("/{recording_id}/envelope-cap/analyze", response_model=EnvelopeCapAnalyzeResponse)
async def analyze_envelope_cap(
    recording_id: str,
    payload: EnvelopeCapAnalyzeRequest,
    request: Request,
):
    """Compute exploratory band-limited Hilbert envelope CAP states with gap isolation and provenance."""
    control = ResearchAnalysisExecutionControl()
    try:
        return await execute_request_owned_analysis(
            request, control,
            lambda: request.app.state.envelope_cap_service.analyze(
                recording_id, payload,
                request_id=getattr(request.state, "request_id", None),
                check_cancelled=control.check_cancelled,
            ),
        )
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "ENVELOPE_CAP_CANCELLED", "包络共激活模式请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except EnvelopeCapUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except ValueError as exc:
        return error_response(request, 422, "ENVELOPE_CAP_REQUEST_INVALID", str(exc))
