"""Safe inspection and cleanup for inactive backend logs and temp export artifacts."""

from __future__ import annotations

import logging
import shutil
from logging.handlers import RotatingFileHandler
from pathlib import Path


class CacheDiskBusyError(RuntimeError):
    """Raised when an active operation prevents clearing temporary export files."""


class CacheDiskUnsafeError(ValueError):
    """Raised when a target directory or entry contains a symlink or junction."""


def _validate_dir(directory: Path, label: str) -> Path:
    resolved_target = directory.absolute()
    if resolved_target.resolve() != resolved_target or any(
        path.is_symlink() or path.is_junction() for path in (resolved_target, *resolved_target.parents)
    ):
        raise CacheDiskUnsafeError(f"{label}包含链接，未执行操作。")
    return resolved_target


def active_backend_log_paths() -> set[Path]:
    logger = logging.getLogger("brain_platform")
    paths: set[Path] = set()
    for handler in logger.handlers:
        if isinstance(handler, RotatingFileHandler):
            try:
                paths.add(Path(handler.baseFilename).resolve())
            except OSError:
                continue
    return paths


def _inactive_log_files(log_dir: Path) -> list[Path]:
    directory = _validate_dir(log_dir, "后端日志目录")
    if not directory.exists():
        return []
    active = active_backend_log_paths()
    files: list[Path] = []
    for entry in directory.iterdir():
        if entry.is_symlink() or entry.is_junction():
            raise CacheDiskUnsafeError("后端日志目录包含链接，未执行操作。")
        if not entry.is_file():
            continue
        name = entry.name
        if ".log" not in name:
            continue
        if entry.resolve() in active:
            continue
        files.append(entry)
    return files


def inspect_inactive_logs(log_dir: Path | None) -> tuple[int, int]:
    if log_dir is None:
        return (0, 0)
    try:
        files = _inactive_log_files(log_dir)
    except (OSError, CacheDiskUnsafeError):
        return (0, 0)
    count = 0
    total = 0
    for path in files:
        try:
            total += path.stat().st_size
            count += 1
        except OSError:
            continue
    return (count, total)


def clear_inactive_logs(log_dir: Path | None) -> tuple[int, int]:
    if log_dir is None:
        return (0, 0)
    files = _inactive_log_files(log_dir)
    deleted = 0
    freed = 0
    for path in files:
        try:
            size = path.stat().st_size
            path.unlink()
            deleted += 1
            freed += size
        except (PermissionError, FileNotFoundError):
            continue
    return (deleted, freed)


def _temp_export_entries(export_dir: Path) -> list[Path]:
    directory = _validate_dir(export_dir, "临时导出目录")
    if not directory.exists():
        return []
    entries: list[Path] = []
    for entry in directory.iterdir():
        if entry.is_symlink() or entry.is_junction():
            raise CacheDiskUnsafeError("临时导出目录包含链接，未执行操作。")
        if entry.is_dir() and entry.name.startswith("signal-"):
            entries.append(entry)
        elif entry.is_file():
            entries.append(entry)
    return entries


def _entry_stats(entry: Path) -> tuple[int, int]:
    if entry.is_file():
        try:
            return (1, entry.stat().st_size)
        except OSError:
            return (0, 0)
    count = 0
    total = 0
    for child in entry.rglob("*"):
        if child.is_symlink() or child.is_junction():
            raise CacheDiskUnsafeError("临时导出目录包含链接，未执行操作。")
        if child.is_file():
            try:
                total += child.stat().st_size
                count += 1
            except OSError:
                continue
    return (count, total)


def inspect_temp_exports(export_dir: Path | None) -> tuple[int, int]:
    if export_dir is None:
        return (0, 0)
    try:
        entries = _temp_export_entries(export_dir)
        files = 0
        total = 0
        for entry in entries:
            c, b = _entry_stats(entry)
            files += c
            total += b
        return (files, total)
    except (OSError, CacheDiskUnsafeError):
        return (0, 0)


def clear_temp_exports(export_dir: Path | None, *, export_gate=None) -> tuple[int, int]:
    if export_dir is None:
        return (0, 0)
    if export_gate is not None:
        if not export_gate.acquire(blocking=False):
            raise CacheDiskBusyError("正在导出录音，请等待导出完成后重试。")
    try:
        entries = _temp_export_entries(export_dir)
        deleted = 0
        freed = 0
        for entry in entries:
            c, b = _entry_stats(entry)
            try:
                if entry.is_dir():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
                deleted += c
                freed += b
            except (PermissionError, FileNotFoundError):
                continue
        return (deleted, freed)
    finally:
        if export_gate is not None:
            export_gate.release()
