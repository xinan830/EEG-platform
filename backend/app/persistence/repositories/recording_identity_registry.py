"""SQLite repository for audited recording identity registry and corrections."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.persistence import connect_database


class RecordingIdentityRegistryRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def ensure_tables(self) -> None:
        with connect_database(self._database_path) as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS recording_identity_registry (
                    recording_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    subject_key TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    identity_version INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS recording_identity_corrections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recording_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    subject_key TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    identity_version INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    verified_by TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                )"""
            )

    def record_correction(
        self,
        recording_id: str,
        project_id: str,
        subject_key: str,
        session_key: str,
        source_sha256: str,
        reason: str,
        verified_by: str,
        recorded_at: str,
    ) -> int:
        with connect_database(self._database_path) as conn:
            row = conn.execute(
                "SELECT identity_version FROM recording_identity_registry WHERE recording_id = ?",
                (recording_id,),
            ).fetchone()
            next_ver = (int(row["identity_version"]) + 1) if row else 1
            conn.execute(
                """INSERT INTO recording_identity_registry
                   (recording_id, project_id, subject_key, session_key, source_sha256, identity_version, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(recording_id) DO UPDATE SET
                   project_id=excluded.project_id, subject_key=excluded.subject_key,
                   session_key=excluded.session_key, source_sha256=excluded.source_sha256,
                   identity_version=excluded.identity_version, updated_at=excluded.updated_at""",
                (recording_id, project_id, subject_key, session_key, source_sha256, next_ver, recorded_at),
            )
            conn.execute(
                """INSERT INTO recording_identity_corrections
                   (recording_id, project_id, subject_key, session_key, source_sha256, identity_version, reason, verified_by, recorded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (recording_id, project_id, subject_key, session_key, source_sha256, next_ver, reason, verified_by, recorded_at),
            )
        return next_ver

    def get(self, recording_id: str) -> dict[str, Any] | None:
        with connect_database(self._database_path) as conn:
            row = conn.execute(
                "SELECT project_id, subject_key, session_key, source_sha256, identity_version FROM recording_identity_registry WHERE recording_id = ?",
                (recording_id,),
            ).fetchone()
        return dict(row) if row else None
