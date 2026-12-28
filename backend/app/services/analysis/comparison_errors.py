"""Domain exceptions raised by EEG comparison services (no HTTP imports)."""

from __future__ import annotations

from typing import Any


class ComparisonDomainError(ValueError):
    """Transport-agnostic error preserving status_code and structured detail."""

    def __init__(self, status_code: int, detail: Any) -> None:
        self.status_code = int(status_code)
        self.detail = detail
        if isinstance(detail, dict):
            self.code = str(detail.get("code") or "COMPARISON_INVALID")
            message = str(detail.get("message") or detail)
        else:
            self.code = "COMPARISON_INVALID"
            message = str(detail)
        super().__init__(message)
