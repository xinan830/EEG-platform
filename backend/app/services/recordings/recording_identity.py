"""Recording source and channel identity backfill helpers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app.persistence.repositories.recording import RecordingRepository


RECORDING_IMPORT_VERSION = "recording-import-v1"


def canonical_channel_label(value: str) -> str:
    return " ".join(str(value).strip().split())


def backfill_recording_identity(database_path: Path, storage_dir: Path) -> None:
    """Fill additive provenance for legacy rows without requiring source recovery."""
    repo = RecordingRepository(database_path)
    rows = repo.list_incomplete_identity_rows()
    updates = []
    for row in rows:
        path = Path(storage_dir) / row["stored_name"]
        digest = row["source_sha256"]
        byte_size = row["file_size_bytes"]
        if (not digest or byte_size is None) and path.is_file():
            if not digest:
                digest = _sha256_file(path)
            byte_size = path.stat().st_size
        labels = json.loads(row["channels_json"] or "[]")
        raw_labels = json.loads(row["raw_channel_labels_json"] or "[]") or labels
        canonical = json.loads(row["canonical_channel_labels_json"] or "[]") or [
            canonical_channel_label(name) for name in raw_labels
        ]
        types = json.loads(row["channel_types_json"] or "[]") or ["unknown"] * len(raw_labels)
        units = json.loads(row["channel_units_json"] or "[]") or ["unknown"] * len(raw_labels)
        fields = ("raw_channel_labels_json", "canonical_channel_labels_json", "channel_types_json", "channel_units_json")
        if (digest == row["source_sha256"] and byte_size == row["file_size_bytes"]
                and (not raw_labels or all(row[field] not in (None, "", "[]") for field in fields))):
            continue
        updates.append((
            digest, byte_size, json.dumps(raw_labels, ensure_ascii=False),
            json.dumps(canonical, ensure_ascii=False), json.dumps(types, ensure_ascii=False),
            json.dumps(units, ensure_ascii=False), row["id"],
        ))
    repo.update_identity_backfill(updates)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
