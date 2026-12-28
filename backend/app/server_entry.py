"""
PyInstaller 打包入口 —— 不要直接运行此文件用于开发。
开发环境请继续使用：uvicorn app.main:app --reload --no-access-log
"""
import os
import signal
import sys
from pathlib import Path


def _resolve_storage_root() -> Path:
    """
    打包后 sys.frozen=True，可执行文件位于 backend/ 子目录，
    storage/ 与 backend/ 同级，即 executable/../storage/
    """
    configured = os.environ.get("BRAIN_STORAGE_ROOT")
    if configured:
        return Path(configured)
    if getattr(sys, "frozen", False):
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "BrainPlatform" / "storage"
        exe_dir = Path(sys.executable).parent
        return exe_dir.parent / "storage"
    else:
        # 非打包模式：fallback 到原有逻辑（PROJECT_ROOT/storage）
        return Path(__file__).resolve().parents[2] / "storage"


# 在 import app.main 之前先注入环境变量，让 config.py 读取
storage_root = _resolve_storage_root()
os.environ.setdefault("BRAIN_STORAGE_ROOT", str(storage_root))


def _owner_pipe_closed() -> bool:
    """Check the private WPF pipe without locking fd 0 during native imports."""
    import ctypes
    import msvcrt

    handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
    available = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(available), None)
    return not ok or available.value > 0


if __name__ == "__main__":
    from multiprocessing import freeze_support
    freeze_support()
    import uvicorn

    port = int(os.environ.get("BRAIN_BACKEND_PORT", "8000"))
    config = uvicorn.Config(
        "app.main:app",
        host="127.0.0.1",
        port=port,
        log_level="warning",
        # 打包后不能用 reload
        reload=False,
    )
    class DesktopServer(uvicorn.Server):
        async def on_tick(self, counter: int) -> bool:
            return _owner_pipe_closed() or await super().on_tick(counter)

    if hasattr(signal, "SIGBREAK"):
        # Uvicorn replays the received signal after lifespan teardown.
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    owned = os.environ.pop("BRAIN_OWNER_STDIN", "") == "1"
    if owned and (sys.platform != "win32" or sys.stdin is None):
        raise SystemExit("Missing Windows backend owner pipe")
    server = DesktopServer(config) if owned else uvicorn.Server(config)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    if not server.started:
        raise SystemExit(3)
