"""HTTP API endpoints for offline EEG sleep staging."""

from __future__ import annotations

import logging
from time import perf_counter
from typing import Optional

from fastapi import APIRouter, Query, Request

from app.core.api_contract import error_response
from app.models.sleep_staging import (
    SleepStagingOptionsResponse,
    SleepStagingRequest,
    SleepStagingResponse,
)
from app.models.sleep_microstructure import SleepMicrostructureRequest, SleepMicrostructureResponse
from app.scientific.primitives.sleep_staging import SleepStagingUnavailableError

logger = logging.getLogger("brain_platform.sleep_staging")
router = APIRouter(prefix="/api/recordings", tags=["sleep-staging"])


@router.get("/{recording_id}/sleep-staging/options", response_model=SleepStagingOptionsResponse)
def get_sleep_staging_options(
    recording_id: str,
    request: Request,
    montage_id: Optional[str] = Query(default=None),
):
    try:
        return request.app.state.sleep_staging_service.get_options(recording_id, montage_id=montage_id)
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SleepStagingUnavailableError as exc:
        return error_response(request, exc.status_code, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "SLEEP_STAGING_REQUEST_INVALID", str(exc))


@router.post("/{recording_id}/sleep-staging", response_model=SleepStagingResponse)
def compute_sleep_staging(
    recording_id: str,
    payload: SleepStagingRequest,
    request: Request,
):
    started = perf_counter()
    try:
        result = request.app.state.sleep_staging_service.compute_sleep_staging(recording_id, payload)
        logger.info(
            "sleep_staging request_id=%s recording_id=%s mode=%s epochs=%d total_ms=%.1f",
            getattr(request.state, "request_id", "unknown"),
            recording_id,
            result.provenance.modality_mode,
            result.provenance.epoch_count,
            (perf_counter() - started) * 1000.0,
        )
        return result
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SleepStagingUnavailableError as exc:
        return error_response(request, exc.status_code, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "SLEEP_STAGING_REQUEST_INVALID", str(exc))


@router.post("/{recording_id}/sleep-microstructure", response_model=SleepMicrostructureResponse)
def compute_sleep_microstructure(recording_id: str, payload: SleepMicrostructureRequest, request: Request):
    try:
        return request.app.state.sleep_microstructure_service.compute(recording_id, payload)
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SleepStagingUnavailableError as exc:
        return error_response(request, exc.status_code, exc.code, exc.message)
    except ValueError as exc:
        return error_response(request, 422, "SLEEP_MICROSTRUCTURE_REQUEST_INVALID", str(exc))
