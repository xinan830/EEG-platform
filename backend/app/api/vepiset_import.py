import asyncio
import json
import logging
import threading
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.requests import ClientDisconnect

from app.core.api_contract import error_response
from app.services.recordings.continuous_mat import convert_continuous_safe
from app.services.recordings.vepiset_mat import (
    VepisetImportError,
    append_mat_chunk,
    convert_vepiset_safe,
    create_temp_export,
)

logger = logging.getLogger("brain_platform.api.vepiset_import")
router = APIRouter()


@router.post("/continuous/convert")
@router.post("/vepiset/convert")
async def prepare_mat(request: Request, unit: Literal["V", "mV", "uV"],
                      layout: Literal["vepiset_mat", "continuous_mat", "eeglab_set"] = "vepiset_mat"):
    request_id = getattr(request.state, "request_id", None)
    export, source = create_temp_export()
    cancelled = threading.Event()

    def _check_cancelled() -> None:
        if cancelled.is_set():
            raise VepisetImportError("MAT 转换已取消。")

    async def _watch_disconnect() -> None:
        while not cancelled.is_set():
            if await request.is_disconnected():
                cancelled.set()
                return
            await asyncio.sleep(0.1)

    watcher = None
    try:
        # Never call request.is_disconnected() inside request.stream(): Starlette's
        # is_disconnected() invokes receive() and silently discards queued body chunks.
        with source.open("wb") as stream:
            async for chunk in request.stream():
                append_mat_chunk(stream, chunk)
        if await request.is_disconnected():
            cancelled.set()
            export.cleanup()
            return error_response(request, 499, "VEPISET_MAT_CANCELLED", "客户端已断开，MAT 转换已取消。")
        watcher = asyncio.create_task(_watch_disconnect())
        args = (source, export.output_path, unit, _check_cancelled)
        worker = asyncio.create_task(asyncio.to_thread(convert_vepiset_safe, *args) if layout == "vepiset_mat"
                                     else asyncio.to_thread(convert_continuous_safe, *args, layout))
        try:
            provenance = await asyncio.shield(worker)
        except asyncio.CancelledError:
            cancelled.set()
            try:
                await worker
            except Exception:
                pass
            raise
        logger.info("vepiset_mat_converted request_id=%s unit=%s", request_id, unit)
        headers = {"X-Conversion-Provenance": json.dumps(provenance, ensure_ascii=True, separators=(",", ":"))}
        return FileResponse(
            export.output_path,
            media_type="application/octet-stream",
            headers=headers,
            background=BackgroundTask(export.cleanup),
        )
    except ClientDisconnect:
        cancelled.set()
        export.cleanup()
        logger.info("vepiset_mat_disconnected request_id=%s unit=%s", request_id, unit)
        return error_response(request, 499, "VEPISET_MAT_CANCELLED", "客户端已断开，MAT 转换已取消。")
    except VepisetImportError as exc:
        export.cleanup()
        logger.warning("vepiset_mat_rejected request_id=%s unit=%s error=%s", request_id, unit, exc)
        return error_response(request, 422, "VEPISET_MAT_INVALID", str(exc))
    except BaseException:
        cancelled.set()
        export.cleanup()
        raise
    finally:
        if watcher is not None:
            watcher.cancel()
