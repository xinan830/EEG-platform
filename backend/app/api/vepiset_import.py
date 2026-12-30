import logging
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.core.api_contract import error_response
from app.services.recordings.vepiset_mat import (
    VepisetImportError,
    append_mat_chunk,
    convert_vepiset_safe,
    create_temp_export,
)

logger = logging.getLogger("brain_platform.api.vepiset_import")
router = APIRouter()


@router.post("/vepiset/convert")
async def prepare_mat(request: Request, unit: Literal["V", "mV", "uV"]):
    request_id = getattr(request.state, "request_id", None)
    export, source = create_temp_export()
    try:
        with source.open("wb") as stream:
            async for chunk in request.stream():
                append_mat_chunk(stream, chunk)
        await run_in_threadpool(convert_vepiset_safe, source, export.output_path, unit)
        logger.info("vepiset_mat_converted request_id=%s unit=%s", request_id, unit)
        return FileResponse(
            export.output_path,
            media_type="application/octet-stream",
            background=BackgroundTask(export.cleanup),
        )
    except VepisetImportError as exc:
        export.cleanup()
        logger.warning("vepiset_mat_rejected request_id=%s unit=%s error=%s", request_id, unit, exc)
        return error_response(request, 422, "VEPISET_MAT_INVALID", str(exc))
    except BaseException:
        export.cleanup()
        raise
