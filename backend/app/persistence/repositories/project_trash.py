"""SQLite repository for per-project recording trash operations."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from app.persistence import connect_database
from app.persistence.repositories.project import ProjectRepository


class ProjectTrashRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def _connect(self) -> sqlite3.Connection:
        return connect_database(self._database_path, foreign_keys=True)

    def list_trashed_sessions(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT s.*, u.local_code AS subject_code, COALESCE(u.name, '') AS subject_name, u.sex AS subject_sex
                   FROM sessions s LEFT JOIN subjects u ON u.subject_id = s.subject_id
                   WHERE s.project_id = ? AND s.trashed_at IS NOT NULL
                   ORDER BY s.trashed_at DESC""",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def trash_session(self, project_id: str, session_id: str, trashed_at: str) -> tuple[dict[str, Any] | None, str | None]:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.recording_id, r.extension FROM sessions s
                   JOIN recordings r ON r.id = s.recording_id
                   WHERE s.session_id = ? AND s.project_id = ? AND s.trashed_at IS NULL""",
                (session_id, project_id),
            ).fetchone()
            if row is None:
                return None, None
            ext = str(row["extension"])
            if ext.casefold() not in {".edf", ".bdf"}:
                return None, ext
            connection.execute(
                "UPDATE sessions SET trashed_at = ? WHERE session_id = ? AND project_id = ? AND trashed_at IS NULL",
                (trashed_at, session_id, project_id),
            )
            ProjectRepository.touch_project_updated_at(connection, project_id, trashed_at)
            updated = connection.execute(
                """SELECT s.*, u.local_code AS subject_code, COALESCE(u.name, '') AS subject_name, u.sex AS subject_sex
                   FROM sessions s LEFT JOIN subjects u ON u.subject_id = s.subject_id
                   WHERE s.session_id = ? AND s.project_id = ?""",
                (session_id, project_id),
            ).fetchone()
        return (dict(updated) if updated else None), ext

    def restore_session(self, project_id: str, session_id: str, updated_at: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            result = connection.execute(
                "UPDATE sessions SET trashed_at = NULL WHERE session_id = ? AND project_id = ? AND trashed_at IS NOT NULL",
                (session_id, project_id),
            )
            if result.rowcount != 1:
                return None
            ProjectRepository.touch_project_updated_at(connection, project_id, updated_at)
            row = connection.execute(
                """SELECT s.*, u.local_code AS subject_code, COALESCE(u.name, '') AS subject_name, u.sex AS subject_sex
                   FROM sessions s LEFT JOIN subjects u ON u.subject_id = s.subject_id
                   WHERE s.session_id = ? AND s.project_id = ?""",
                (session_id, project_id),
            ).fetchone()
        return dict(row) if row else None

    def purge_trashed_session(self, project_id: str, session_id: str, updated_at: str) -> tuple[str, str] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.recording_id, r.extension FROM sessions s
                   JOIN recordings r ON r.id = s.recording_id
                   WHERE s.session_id = ? AND s.project_id = ? AND s.trashed_at IS NOT NULL""",
                (session_id, project_id),
            ).fetchone()
            if row is None:
                return None
            ext = str(row["extension"])
            if ext.casefold() in {".edf", ".bdf"}:
                connection.execute(
                    "DELETE FROM sessions WHERE session_id = ? AND project_id = ? AND trashed_at IS NOT NULL",
                    (session_id, project_id),
                )
                ProjectRepository.touch_project_updated_at(connection, project_id, updated_at)
            return str(row["recording_id"]), ext

    def empty_trashed_sessions(self, project_id: str, updated_at: str) -> list[str]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT s.session_id, s.recording_id, r.extension FROM sessions s
                   JOIN recordings r ON r.id = s.recording_id
                   WHERE s.project_id = ? AND s.trashed_at IS NOT NULL""",
                (project_id,),
            ).fetchall()
            targets = [(str(r["session_id"]), str(r["recording_id"])) for r in rows if str(r["extension"]).casefold() in {".edf", ".bdf"}]
            if not targets:
                return []
            connection.executemany(
                "DELETE FROM sessions WHERE session_id = ? AND project_id = ?",
                [(sid, project_id) for sid, _ in targets],
            )
            ProjectRepository.touch_project_updated_at(connection, project_id, updated_at)
            return [rid for _, rid in targets]
