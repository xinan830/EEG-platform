"""HTTP endpoints for static Tort MI Phase-Amplitude Coupling (PAC) analysis."""

from __future__ import annotations

import asyncio
from concurrent.futures import CancelledError
from contextlib import suppress

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.pac import PacAnalyzeRequest, PacAnalyzeResponse
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.services.analysis.pac_service import PacService, PacUnavailableError
from app.services.analysis.pac_execution import PacExecutionControl


router = APIRouter(prefix="/api/recordings", tags=["pac"])


def _service(request: Request) -> PacService:
    return request.app.state.pac_service


class PacRequestCancelled(RuntimeError):
    """Worker acknowledged a disconnected or cancelled request."""


async def _analyze_until_disconnected(request: Request, recording_id: str,
                                      body: PacAnalyzeRequest) -> PacAnalyzeResponse:
    control = PacExecutionControl(getattr(request.state, "request_id", None))

    def compute() -> PacAnalyzeResponse:
        try:
            return _service(request).analyze(recording_id, body,
                request_id=control.request_id, execution_control=control)
        except CancelledError as exc:
            raise PacRequestCancelled() from exc

    worker = asyncio.create_task(asyncio.to_thread(compute))
    try:
        while not worker.done():
            await asyncio.wait({worker}, timeout=0.05)
            if await request.is_disconnected():
                control.cancel()
                with suppress(PacRequestCancelled):
                    await asyncio.shield(worker)
                raise PacRequestCancelled()
        return await worker
    finally:
        # Cancelling an asyncio wrapper alone never stops its native worker.
        # Signal it, then join at a cooperative boundary before releasing this request.
        control.cancel()
        if not worker.done():
            with suppress(PacRequestCancelled):
                await asyncio.shield(worker)


@router.post("/{recording_id}/pac/analyze", response_model=PacAnalyzeResponse)
async def analyze_pac_endpoint(
    recording_id: str,
    request: Request,
    body: PacAnalyzeRequest,
) -> PacAnalyzeResponse | object:
    """Compute Tort MI comodulogram with circular-shift surrogates and BH-FDR correction."""
    try:
        response = await _analyze_until_disconnected(request, recording_id, body)
        audit = getattr(request.app.state, "audit_service", None)
        if audit is not None:
            audit.record(
                "pac.analyze",
                str(getattr(request.state, "request_id", "unknown")),
                recording_id=recording_id,
                parameters={
                    "start_s": response.start_s,
                    "end_s": response.end_s,
                    "channels": len(response.channel_names),
                    "n_surrogates": response.n_surrogates,
                    "family_size": response.family_size,
                    "algorithm_version": response.algorithm_version,
                },
            )
        return response
    except PacRequestCancelled:
        return error_response(request, 499, "PAC_REQUEST_CANCELLED", "PAC 请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在。")
    except PacUnavailableError as exc:
        return error_response(request, 409, exc.code, exc.message)
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except ValueError as exc:
        return error_response(request, 422, "PAC_REQUEST_INVALID", str(exc))
