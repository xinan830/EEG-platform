"""FAA periods use explicit sample controls; arbitrary event labels never trigger analysis."""

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.services.live_analysis.faa_period_contracts import FaaPeriodStart, FaaPeriodFinish, FaaPeriodResult
from app.services.live_analysis.live_recording_access import LiveRecordingAccessError

router = APIRouter(prefix="/api/live-recordings/sessions/{session_id}/faa-periods", tags=["live-recordings"])


def _error(request, exc):
    status = 404 if exc.code in {"FAA_PERIOD_NOT_FOUND", "LIVE_SESSION_NOT_FOUND"} else 409 if exc.code in {
        "FAA_PERIOD_CONFLICT", "FAA_PERIOD_FINISH_CONFLICT", "FAA_PERIOD_BUSY", "FAA_PERIOD_MONTAGE_CHANGED",
    } else 422
    return error_response(request, status, exc.code, str(exc))


@router.post("", response_model=FaaPeriodResult, status_code=201)
def start_period(session_id: str, payload: FaaPeriodStart, request: Request):
    try:
        source = request.app.state.live_recording_access_service.require(session_id)
        return request.app.state.faa_period_service.start(source, payload)
    except LiveRecordingAccessError as exc:
        return _error(request, exc)


@router.post("/{period_id}/finish", response_model=FaaPeriodResult)
def finish_period(session_id: str, period_id: str, payload: FaaPeriodFinish, request: Request):
    try:
        source = request.app.state.live_recording_access_service.require(session_id)
        if source.montage_revision != payload.montage_revision:
            raise LiveRecordingAccessError("FAA_PERIOD_MONTAGE_CHANGED", "当前导联与结束边界不一致。")
        return request.app.state.faa_period_service.finish(session_id, period_id, payload)
    except LiveRecordingAccessError as exc:
        return _error(request, exc)


@router.get("/{period_id}", response_model=FaaPeriodResult)
def get_period(session_id: str, period_id: str, request: Request):
    try:
        request.app.state.live_recording_access_service.require(session_id)
        return request.app.state.faa_period_service.get(session_id, period_id)
    except LiveRecordingAccessError as exc:
        return _error(request, exc)


@router.delete("/{period_id}", status_code=204)
def cancel_period(session_id: str, period_id: str, request: Request):
    request.app.state.faa_period_service.cancel(session_id, period_id)
