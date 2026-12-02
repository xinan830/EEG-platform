"""Availability guards for retired algorithm identities."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.api_contract import error_response


RETIRED_ALGORITHM_ERROR_CODE = "RETIRED_ALGORITHM_UNAVAILABLE"


class RetiredAlgorithmUnavailableError(ValueError):
    def __init__(self, algorithm_id: str):
        self.algorithm_id = algorithm_id
        super().__init__(f"算法 {algorithm_id} 已退役，历史科学结果不可读取或重新计算。")


def retired_algorithm_id(run: Any) -> str | None:
    if getattr(run, "analysis_type", None) != "official_algorithm":
        return None
    config = getattr(run, "config", None)
    algorithm_id = config.get("algorithm_id") if isinstance(config, dict) else None
    return algorithm_id if isinstance(algorithm_id, str) and algorithm_id.startswith("tnk_") else None


def require_active_algorithm(run: Any) -> None:
    algorithm_id = retired_algorithm_id(run)
    if algorithm_id is not None:
        require_active_algorithm_id(algorithm_id)


def require_active_algorithm_id(algorithm_id: str) -> None:
    if algorithm_id.startswith("tnk_"):
        raise RetiredAlgorithmUnavailableError(algorithm_id)


def retired_algorithm_error(algorithm_id: str) -> dict[str, object]:
    return {
        "code": RETIRED_ALGORITHM_ERROR_CODE,
        "message": f"算法 {algorithm_id} 已退役，历史结果不可重新计算或读取。",
        "stage": "availability",
        "details": {"algorithm_id": algorithm_id},
    }


async def retired_algorithm_exception_handler(request: Request, exc: RetiredAlgorithmUnavailableError) -> JSONResponse:
    return error_response(request, 410, RETIRED_ALGORITHM_ERROR_CODE, str(exc))
