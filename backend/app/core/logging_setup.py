"""Bounded, file-backed diagnostics for the local scientific engine."""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from logging.handlers import RotatingFileHandler
import re


LOGGER_NAME = "brain_platform"
MAX_LOG_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5
MAX_LOG_FILES = 30
_LOG_PATH = re.compile(r"(?i)(?:\b[A-Z]:[\\/]|\\\\|/(?:Users|home)/)(?:[^\s\"<>|]|[ \t](?!\w+=))+")
_SECRET_PAIR = re.compile(r"(?i)\b(authorization|token|password|secret)[ \t]*[=:][ \t]*(?:[^\s]|[ \t](?!\w+=))+")


def redact_log_text(text: str) -> str:
    """Redact local filesystem paths and secret tokens without truncating trailing fields."""
    out = _LOG_PATH.sub("<path>", text)
    return _SECRET_PAIR.sub(r"\1=<redacted>", out)


def prune_old_logs(log_dir: Path, pattern: str = "backend-*.log*", max_files: int = MAX_LOG_FILES) -> int:
    """Keep at most ``max_files`` newest rotated log files."""
    if max_files <= 0 or not log_dir.exists():
        return 0
    files = sorted(
        (p for p in log_dir.glob(pattern) if p.is_file()),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    removed = 0
    for stale in files[max_files:]:
        try:
            stale.unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return removed


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact_log_text(super().format(record))


def configure_logging(storage_root: Path, *, force: bool = False) -> Path | None:
    """Configure application diagnostics and return the current log path.

    The file handler is deliberately scoped to the ``brain_platform`` logger so
    importing the app does not unexpectedly replace uvicorn or test handlers.
    """
    logger = logging.getLogger(LOGGER_NAME)
    if force:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(os.environ.get("BRAIN_LOG_LEVEL", "INFO").upper())
    logger.propagate = False
    if logger.handlers:
        return next((Path(handler.baseFilename) for handler in logger.handlers
                     if isinstance(handler, RotatingFileHandler)), None)

    formatter = _RedactingFormatter(
        "%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )
    stream = logging.StreamHandler(sys.stderr)
    stream.setFormatter(formatter)
    logger.addHandler(stream)

    try:
        log_dir = Path(storage_root) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        prune_old_logs(log_dir)
        log_path = log_dir / f"backend-{datetime.now().strftime('%Y%m%d')}.log"
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=MAX_LOG_BYTES,
            backupCount=BACKUP_COUNT,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        return log_path
    except (OSError, ValueError):
        logger.warning("backend_log_file_unavailable storage_root=%s", Path(storage_root))
        return None
