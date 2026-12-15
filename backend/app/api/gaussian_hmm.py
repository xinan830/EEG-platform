"""HTTP API endpoint for observation-space EEG Gaussian-HMM analysis."""

from __future__ import annotations

import asyncio
from concurrent.futures import CancelledError
from contextlib import suppress
from threading import Event

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.gaussian_hmm import GaussianHmmAnalyzeRequest, GaussianHmmAnalyzeResponse
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import EnvelopeCapUnavailableError, GaussianHmmUnavailableError

router = APIRouter(prefix="/api/recordings", tags=["gaussian-hmm"])


class _GaussianHmmCancelled(RuntimeError):
    pass


@router.post("/{recording_id}/gaussian-hmm/analyze", response_model=GaussianHmmAnalyzeResponse)
async def analyze_gaussian_hmm(
    recording_id: str,
    payload: GaussianHmmAnalyzeRequest,
    request: Request,
):
    """Fit observation-space Gaussian-HMM over contiguous clean band-limited envelope runs."""
    cancel_event = Event()

    def check_cancelled() -> None:
        if cancel_event.is_set():
            raise CancelledError("GAUSSIAN_HMM_CANCELLED")

    def compute() -> GaussianHmmAnalyzeResponse:
        try:
            return request.app.state.gaussian_hmm_service.analyze(
                recording_id,
                payload,
                request_id=getattr(request.state, "request_id", None),
                check_cancelled=check_cancelled,
            )
        except CancelledError as exc:
            raise _GaussianHmmCancelled() from exc

    worker = asyncio.create_task(asyncio.to_thread(compute))
    try:
        while not worker.done():
            await asyncio.wait({worker}, timeout=0.05)
            if await request.is_disconnected():
                cancel_event.set()
                with suppress(_GaussianHmmCancelled):
                    await asyncio.shield(worker)
                return error_response(request, 499, "GAUSSIAN_HMM_CANCELLED", "Gaussian-HMM 请求已取消。")
        return await worker
    except _GaussianHmmCancelled:
        return error_response(request, 499, "GAUSSIAN_HMM_CANCELLED", "Gaussian-HMM 请求已取消。")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except (GaussianHmmUnavailableError, EnvelopeCapUnavailableError) as exc:
        return error_response(request, 409, exc.code, exc.message)
    except IcaReviewError as exc:
        return error_response(request, 409, exc.code, str(exc))
    except ValueError as exc:
        return error_response(request, 422, "GAUSSIAN_HMM_REQUEST_INVALID", str(exc))
    finally:
        cancel_event.set()
        if not worker.done():
            with suppress(_GaussianHmmCancelled):
                await asyncio.shield(worker)
