"""Stable errors raised while staging and publishing EDF/BDF imports."""

class RecordingImportError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 422, details: dict[str, object] | None = None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.details = details
