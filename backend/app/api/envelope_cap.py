"""HTTP API endpoint for exploratory band-limited EEG envelope co-activation patterns."""

from __future__ import annotations

import asyncio
from concurrent.futures import CancelledError
from contextlib import suppress
from threading import Event

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.envelope_cap import EnvelopeCapAnalyzeRequest, EnvelopeCapAnalyzeResponse
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import EnvelopeCapUnavailableError

router = APIRouter(prefix="/api/recordings", tags=["envelope-cap"])


class _EnvelopeCapCancelled(RuntimeError):
    pass


@router.post("/{recording_id}/envelope-cap/analyze", response_model=EnvelopeCapAnalyzeResponse)
async def analyze_envelope_cap(
    recording_id: str,
    payload: EnvelopeCapAnalyzeRequest,
    request: Request,
):
    """Compute exploratory band-limited Hilbert envelope CAP states with gap isolation and provenance."""
    cancel_event = Event()

    def check_cancelled() -> None:
        if cancel_event.is_set():
            raise CancelledError("ENVELOPE_CAP_CANCELLED")

    def compute() -> EnvelopeCapAnalyzeResponse:
        try:
            return request.app.state.envelope_cap_service.analyze(
                recording_id,
                payload,
                request_id=getattr(request.state, "request_id", None),
                check_cancelled=check_cancelled,
            )
        except CancelledError as exc:
            raise _EnvelopeCapCancelled() from exc

    worker = asyncio.create_task(asyncio.to_thread(compute))
    try:
        while not worker.done():
            await asyncio.wait({worker}, timeout=0.05)
            if await request.is_disconnected():
                cancel_event.set()
                with suppress(_EnvelopeCapCancelled):
                    await asyncio.shield(worker)
                return error_response(request, 499, "ENVELOPE_CAP_CANCELLED", "包络共激活模式请求已取消。")
        return await worker
    except _EnvelopeCapCancelled:
        return error_response(request, 499, "ENVELOPE_CAP_CANCELLED", "包络共激活模式请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except EnvelopeCapUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except ValueError as exc:
        return error_response(request, 422, "ENVELOPE_CAP_REQUEST_INVALID", str(exc))
    finally:
        cancel_event.set()
        if not worker.done():
            with suppress(_EnvelopeCapCancelled):
                await asyncio.shield(worker)
