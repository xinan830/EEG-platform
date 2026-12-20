"""Bounded, cancellation-safe writes for uploaded recordings."""
import asyncio
import hashlib
import os
from collections.abc import AsyncIterable, Awaitable, Callable
from pathlib import Path

from .recording_import_errors import RecordingImportError


async def _stage_io(operation: Callable[[], None]) -> None:
    """Keep writes off the HTTP loop; never close a staging file under a writer."""
    worker = asyncio.create_task(asyncio.to_thread(operation))
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError:
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not worker.cancelled():
            worker.exception()
        raise


async def stage_blocks(stage_path: Path, chunks: AsyncIterable[bytes],
                       check_cancelled: Callable[[], Awaitable[None]]) -> tuple[str, int]:
    digest = hashlib.sha256()
    byte_length = 0
    target = stage_path.open("xb")
    try:
        with target:
            def write_block(block: bytes) -> None:
                if target.write(block) != len(block):
                    raise OSError("incomplete recording write")
                digest.update(block)

            def sync_file() -> None:
                target.flush()
                os.fsync(target.fileno())

            async for chunk in chunks:
                await check_cancelled()
                if not isinstance(chunk, bytes):
                    raise RecordingImportError("RECORDING_IMPORT_CHUNK_INVALID", "上传数据块格式无效。")
                if chunk:
                    await _stage_io(lambda: write_block(chunk))
                    byte_length += len(chunk)
            await check_cancelled()
            await _stage_io(sync_file)
            await check_cancelled()
        if not byte_length:
            raise RecordingImportError("RECORDING_IMPORT_EMPTY", "录制文件不能为空。")
        return digest.hexdigest(), byte_length
    except BaseException:
        stage_path.unlink(missing_ok=True)
        raise
