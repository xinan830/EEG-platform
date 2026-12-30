from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from scipy.io.matlab import MatReadError
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.core.api_contract import error_response
from app.services.recordings.vepiset_mat import convert_vepiset

router = APIRouter()


@router.post("/vepiset/convert")
async def prepare_mat(request: Request, unit: Literal["V", "mV", "uV"]):
    temporary = TemporaryDirectory()
    root = Path(temporary.name)
    source, target = root / "input.mat", root / "signal.bdf"
    try:
        with source.open("wb") as stream:
            async for chunk in request.stream():
                if stream.tell() + len(chunk) > 512 * 1024 * 1024:
                    raise ValueError("MAT 文件超过 512 MiB。")
                stream.write(chunk)
        await run_in_threadpool(convert_vepiset, source, target, unit)
        return FileResponse(target, media_type="application/octet-stream",
                            background=BackgroundTask(temporary.cleanup))
    except (MatReadError, ValueError, TypeError, IndexError, OSError, NotImplementedError) as exc:
        temporary.cleanup()
        return error_response(request, 422, "VEPISET_MAT_INVALID", str(exc))
    except BaseException:
        temporary.cleanup()
        raise
