"""Thin HTTP adapter for loopback WebView T1 MRI display registration."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.core.config import STORAGE_DIR
from app.models.mri_registration import MappingResult, Registration
from app.api.research_analysis_request import execute_request_owned_analysis
from app.scientific.contracts.analysis_execution import ResearchAnalysisCancelled, ResearchAnalysisExecutionControl
from app.services.analysis.mri_registration_service import (
    MriRegistrationRejectedError,
    MriRegistrationService,
    MriTemplateChangedError,
)
from app.services.analysis.mri_registration_store import MriRegistrationStore

router = APIRouter()


def _service(request: Request) -> MriRegistrationService:
    existing = getattr(request.app.state, "mri_registration_service", None)
    if existing is None:
        existing = MriRegistrationService(MriRegistrationStore(STORAGE_DIR / "individual-source" / "registration"))
        request.app.state.mri_registration_service = existing
    return existing


@router.post("/api/source-localization/register-mri", response_model=MappingResult)
async def register_mri(payload: Registration, request: Request):
    control = ResearchAnalysisExecutionControl()
    service = _service(request)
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
