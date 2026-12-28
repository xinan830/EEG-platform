"""Stable errors raised while staging and publishing EDF/BDF imports."""

from app.persistence.database import PersistenceError

_SQLITE_BUSY = 5
_SQLITE_LOCKED = 6
_SQLITE_FULL = 13


class RecordingImportError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 422, details: dict[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.details = details


def publication_error(exc: PersistenceError) -> RecordingImportError:
    if exc.is_integrity:
        return RecordingImportError("RECORDING_IMPORT_CONFLICT", "录音登记冲突，请刷新后重试。", 409)
    code = int(exc.sqlite_errorcode) & 255
    if code in (_SQLITE_BUSY, _SQLITE_LOCKED):
        return RecordingImportError("RECORDING_IMPORT_BUSY", "录音库繁忙，请稍后重试。", 503)
    if code == _SQLITE_FULL:
        return RecordingImportError("RECORDING_IMPORT_STORAGE_FAILED", "录音库磁盘空间不足。", 507)
    return RecordingImportError("RECORDING_IMPORT_DATABASE_FAILED", "录音登记失败，请检查本地数据库。", 500)
