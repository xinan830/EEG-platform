"""Stable errors raised while staging and publishing EDF/BDF imports."""

import sqlite3


class RecordingImportError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 422, details: dict[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.details = details


def publication_error(exc: sqlite3.Error) -> RecordingImportError:
    if isinstance(exc, sqlite3.IntegrityError):
        return RecordingImportError("RECORDING_IMPORT_CONFLICT", "录音登记冲突，请刷新后重试。", 409)
    code = getattr(exc, "sqlite_errorcode", 0) & 255
    if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return RecordingImportError("RECORDING_IMPORT_BUSY", "录音库繁忙，请稍后重试。", 503)
    if code == sqlite3.SQLITE_FULL:
        return RecordingImportError("RECORDING_IMPORT_STORAGE_FAILED", "录音库磁盘空间不足。", 507)
    return RecordingImportError("RECORDING_IMPORT_DATABASE_FAILED", "录音登记失败，请检查本地数据库。", 500)
