"""Encoding helpers for per-window evidence stored alongside dynamic results."""

import json
from typing import Any, Iterable

import numpy as np


def encode_window_evidence(windows: Iterable[Any]) -> np.ndarray:
    """Store each window's JSON separately instead of building one run-sized string."""
    return np.asarray([
        json.dumps(window.evidence, ensure_ascii=False, sort_keys=True)
        for window in windows
    ])


def decode_window_evidence(value: Any) -> list[dict[str, Any]]:
    """Read per-window JSON strings and legacy scalar JSON-list artifacts."""
    array = np.asarray(value)
    if array.ndim == 0:
        decoded = json.loads(str(array.item()))
        if isinstance(decoded, dict):
            return [decoded]
        return [item for item in decoded if isinstance(item, dict)] if isinstance(decoded, list) else []
    decoded = [json.loads(str(item)) for item in array.reshape(-1)]
    return [item for item in decoded if isinstance(item, dict)]
