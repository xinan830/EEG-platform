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


async def comparison_domain_error_handler(request: Request, exc: ComparisonDomainError) -> JSONResponse:
    return await http_exception_handler(
        request,
        StarletteHTTPException(status_code=exc.status_code, detail=exc.detail),
    )
