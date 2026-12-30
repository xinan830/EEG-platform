"""HTTP translations for exceptions owned by scientific and runtime contracts."""

from fastapi import Request
from fastapi.responses import JSONResponse

from app.algorithm_runtime.availability import RETIRED_ALGORITHM_ERROR_CODE, RetiredAlgorithmUnavailableError
from app.core.api_contract import error_response, http_exception_handler
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.services.analysis.comparison_errors import ComparisonDomainError
from app.services.analysis.spikenet2_ied_service import SpikeNet2DomainError
from starlette.exceptions import HTTPException as StarletteHTTPException


async def spikenet2_domain_error_handler(request: Request, exc: SpikeNet2DomainError) -> JSONResponse:
    """Translate SpikeNet2 domain errors into structured HTTP error responses."""
    return error_response(request, exc.status_code, exc.code, str(exc))


async def ica_review_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Keep review prerequisites as stable conflicts through every API wrapper."""
    if not isinstance(exc, IcaReviewError):
        raise TypeError("ica_review_exception_handler received an unrelated exception")
    return error_response(request, 409, exc.code, str(exc))


async def retired_algorithm_exception_handler(request: Request, exc: RetiredAlgorithmUnavailableError) -> JSONResponse:
    return error_response(request, 410, RETIRED_ALGORITHM_ERROR_CODE, str(exc))


async def invalid_current_result_handler(request: Request, exc: Exception) -> JSONResponse:
    return error_response(request, 409, "ALGORITHM_RESULT_INVALID", str(exc))


def comparison_domain_error_response(request: Request, exc: ComparisonDomainError) -> JSONResponse:
    """Return structured ApiError JSON for ComparisonDomainError without stringifying dicts."""
    if isinstance(exc.detail, dict):
        code = str(exc.detail.get("code") or "COMPARISON_DOMAIN_ERROR")
        message = str(exc.detail.get("message") or code)
        details = {k: v for k, v in exc.detail.items() if k not in {"code", "message"}} or None
        return error_response(request, exc.status_code, code, message, details=details)
    return error_response(request, exc.status_code, "COMPARISON_DOMAIN_ERROR", str(exc.detail))


async def comparison_domain_error_handler(request: Request, exc: ComparisonDomainError) -> JSONResponse:
    if isinstance(exc.detail, dict):
        return comparison_domain_error_response(request, exc)
    return await http_exception_handler(
        request,
        StarletteHTTPException(status_code=exc.status_code, detail=exc.detail),
    )
