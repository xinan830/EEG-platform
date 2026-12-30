"""Decoupled recording-scoped display preferences (order, color, visibility).

Stored separately from ``.channel-identities/*.json`` so toggling waveform
visibility, colors, or display order never alters scientific fingerprints,
role revisions, or EEG analysis eligibility.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Sequence
from uuid import uuid4

_lock = RLock()


def presentation_path(storage_dir: str | Path, recording_id: str) -> Path:
    key = hashlib.sha256(str(recording_id).encode("utf-8")).hexdigest()
    return Path(storage_dir) / ".channel-presentation" / f"{key}.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_channel_presentation(
    storage_dir: str | Path | None,
    recording_id: str,
    source_sha256: str | None = None,
) -> dict[int, dict[str, Any]]:
    """Read display-only preferences keyed by ``source_column``."""
    if storage_dir is None:
        return {}
    path = presentation_path(storage_dir, recording_id)
    with _lock:
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return {}
    if not isinstance(payload, dict):
        return {}
    stored_sha = payload.get("source_sha256")
    if source_sha256 and stored_sha and str(stored_sha).casefold() != str(source_sha256).casefold():
        return {}
    entries = payload.get("channels")
    if not isinstance(entries, list):
        return {}
    result: dict[int, dict[str, Any]] = {}
    for row in entries:
        if not isinstance(row, Mapping):
            continue
        col = row.get("source_column")
        if type(col) is not int or col < 0:
            continue
        item: dict[str, Any] = {"source_column": col}
        if isinstance(row.get("show_in_review"), bool):
            item["show_in_review"] = row["show_in_review"]
        if type(row.get("display_order")) is int and row["display_order"] >= 0:
            item["display_order"] = row["display_order"]
        if isinstance(row.get("color"), str) and row["color"].strip():
            item["color"] = row["color"].strip()
        result[col] = item
    return result


def save_channel_presentation(
    storage_dir: str | Path,
    recording_id: str,
    source_sha256: str | None,
    channels: Sequence[Mapping[str, Any]],
    *,
    channel_count: int,
) -> dict[int, dict[str, Any]]:
    """Atomically persist display-only preferences without touching identity sidecars."""
    seen: set[int] = set()
    normalized: list[dict[str, Any]] = []
    for row in channels:
        if not isinstance(row, Mapping):
            raise ValueError("CHANNEL_PRESENTATION_INVALID: 通道显示项格式无效")
        col = row.get("source_column")
        if type(col) is not int or col < 0 or col >= channel_count or col in seen:
            raise ValueError("CHANNEL_PRESENTATION_INVALID: 源列索引无效或重复")
        seen.add(col)
        entry: dict[str, Any] = {"source_column": col}
        show = row.get("show_in_review")
        if show is not None:
            if not isinstance(show, bool):
                raise ValueError("CHANNEL_PRESENTATION_INVALID: show_in_review 必须为布尔值")
            entry["show_in_review"] = show
        order = row.get("display_order")
        if order is not None:
            if type(order) is not int or order < 0:
                raise ValueError("CHANNEL_PRESENTATION_INVALID: display_order 必须为非负整数")
            entry["display_order"] = order
        color = row.get("color")
        if color is not None:
            if not isinstance(color, str) or len(color.strip()) > 32:
                raise ValueError("CHANNEL_PRESENTATION_INVALID: color 格式无效")
            if color.strip():
                entry["color"] = color.strip()
        normalized.append(entry)

    path = presentation_path(storage_dir, recording_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(f".{uuid4().hex}.tmp")
    payload = {
        "schema_version": "channel-presentation-v1",
        "source_sha256": source_sha256,
        "updated_at": _utc_now(),
        "channels": sorted(normalized, key=lambda item: item["source_column"]),
    }
    with _lock:
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return {item["source_column"]: item for item in normalized}
