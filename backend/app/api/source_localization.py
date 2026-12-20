"""HTTP API endpoints for gated standard-template 3D EEG source localization."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.research_analysis_request import execute_request_owned_analysis
from app.core.api_contract import error_response
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.api.mri_registration import router as registration_router
from app.models.individual_source import IndividualSourceRequest, IndividualSourceResponse
from app.models.source_localization import (
    SourceLocalizationGateResponse,
    SourceLocalizationRequest,
    SourceLocalizationResponse,
)
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import SourceLocalizationUnavailableError
from app.services.analysis.source_localization_service import SourceLocalizationRecordingNotFoundError

router = APIRouter(tags=["source-localization"])
router.include_router(registration_router)


@router.get("/api/source-localization/status", response_model=SourceLocalizationGateResponse)
def get_source_localization_status(request: Request, force_refresh: bool = False):
    """Return offline asset, license, geometry, and scientific gate status."""
    return request.app.state.source_localization_service.get_gate_status(force_refresh=force_refresh)


@router.post(
    "/api/recordings/{recording_id}/source-localization/analyze",
    response_model=SourceLocalizationResponse,
)
async def analyze_source_localization(
    recording_id: str,
    payload: SourceLocalizationRequest,
    request: Request,
    compact_summary: bool = False,
):
    """Execute gated standard-template sLORETA estimation on a recording interval."""
    result = await _execute(recording_id, payload, request)
    if compact_summary and isinstance(result, SourceLocalizationResponse):
        active = result.summary_rms_values_f32_b64 if result.summary_mode == "rms" else result.summary_mean_values_f32_b64
        if active and active == result.summary_values_f32_b64:
            return result.model_copy(update={"summary_values_f32_b64": None})
    return result


@router.post("/api/recordings/{recording_id}/source-localization/individual", response_model=IndividualSourceResponse)
async def analyze_individual_source(recording_id: str, payload: IndividualSourceRequest, request: Request):
    """Return native peak coordinates only, never a template mesh."""
    return await _execute(recording_id, payload, request)


async def _execute(recording_id: str, payload: SourceLocalizationRequest | IndividualSourceRequest, request: Request):
    control = ResearchAnalysisExecutionControl()
    try:
        return await execute_request_owned_analysis(
            request, control,
            lambda: request.app.state.source_localization_service.analyze(
                recording_id, payload,
                request_id=getattr(request.state, "request_id", None),
                check_cancelled=control.check_cancelled,
            ),
        )
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "SOURCE_LOCALIZATION_CANCELLED", "源定位请求已取消。")
    except SourceLocalizationRecordingNotFoundError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SourceLocalizationUnavailableError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except ValueError as exc:
        return error_response(request, 422, "SOURCE_LOCALIZATION_REQUEST_INVALID", str(exc))
