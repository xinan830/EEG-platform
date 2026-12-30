"""Thin HTTP adapter for loopback WebView T1 MRI display registration."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.mri_registration import MappingResult, Registration
from app.api.research_analysis_request import execute_request_owned_analysis
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.services.analysis.mri_registration_service import (
    MriRegistrationRejectedError,
    MriRegistrationService,
    MriTemplateChangedError,
)

router = APIRouter()


def _service(request: Request) -> MriRegistrationService | None:
    return getattr(request.app.state, "mri_registration_service", None)


@router.post("/api/source-localization/register-mri", response_model=MappingResult)
async def register_mri(payload: Registration, request: Request):
    service = _service(request)
    if service is None:
        return error_response(request, 503, "MRI_REGISTRATION_UNAVAILABLE", "MRI 配准服务未初始化。")
    control = ResearchAnalysisExecutionControl()
    try:
        return await execute_request_owned_analysis(
            request, control, lambda: service.register(payload, control=control),
        )
    except ResearchAnalysisCancelled:
        return error_response(request, 499, "MRI_REGISTRATION_CANCELLED", "MRI 配准请求已取消。")
    except MriTemplateChangedError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except MriRegistrationRejectedError as exc:
        return error_response(request, 409, exc.code, str(exc))
