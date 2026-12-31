"""SQLite repository for local research projects, subjects, conditions, and sessions."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from app.persistence import connect_database
from app.persistence.database import PersistenceIntegrityError


_PROJECT_SELECT_WITH_COUNT = """
    SELECT p.*,
           COALESCE(c.imported_recording_count, 0) AS imported_recording_count
    FROM projects p
    LEFT JOIN (
        SELECT s.project_id, COUNT(*) AS imported_recording_count
        FROM sessions s
        JOIN recordings r ON r.id = s.recording_id
        WHERE s.trashed_at IS NULL
          AND LOWER(r.extension) IN ('.edf', '.bdf')
        GROUP BY s.project_id
    ) c ON c.project_id = p.project_id
"""


class ProjectRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def _connect(self) -> sqlite3.Connection:
        return connect_database(self._database_path, foreign_keys=True)

    def insert_project(self, values: tuple[Any, ...]) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO projects(project_id, name, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                values,
            )

    def ensure_project(self, values: tuple[Any, ...], project_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO projects(project_id, name, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                values,
            )
            row = connection.execute(
                f"{_PROJECT_SELECT_WITH_COUNT} WHERE p.project_id = ?", (project_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                f"{_PROJECT_SELECT_WITH_COUNT} WHERE p.project_id = ?", (project_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                f"{_PROJECT_SELECT_WITH_COUNT} ORDER BY p.updated_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def insert_subject_row(self, subject_id: str, project_id: str, local_code: str | None,
                           created_at: str, name: str, sex: str | None) -> None:
        try:
            with self._connect() as connection:
                self.insert_subject(connection, subject_id, project_id, local_code, created_at, name, sex)
        except sqlite3.IntegrityError as exc:
            raise PersistenceIntegrityError(str(exc), sqlite_errorcode=getattr(exc, "sqlite_errorcode", 0)) from exc

    def list_subjects(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM subjects WHERE project_id = ? ORDER BY local_code", (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def resolve_subject_row(self, project_id: str, resolver) -> dict[str, Any] | None:
        with self._connect() as connection:
            identity = resolver(connection)
            row = connection.execute("SELECT * FROM subjects WHERE subject_id = ?", (identity,)).fetchone()
        return dict(row) if row else None

    def update_subject(self, project_id: str, subject_id: str, code: str | None, name: str,
                       *, update_sex: bool, sex: str | None) -> dict[str, Any] | None:
        try:
            with self._connect() as connection:
                result = connection.execute(
                    "UPDATE subjects SET local_code = ?, name = ? WHERE subject_id = ? AND project_id = ?",
                    (code, name, subject_id, project_id),
                )
                if result.rowcount != 1:
                    return None
                if update_sex:
                    connection.execute("UPDATE subjects SET sex = ? WHERE subject_id = ?", (sex, subject_id))
                row = connection.execute("SELECT * FROM subjects WHERE subject_id = ?", (subject_id,)).fetchone()
        except sqlite3.IntegrityError as exc:
            raise PersistenceIntegrityError(str(exc), sqlite_errorcode=getattr(exc, "sqlite_errorcode", 0)) from exc
        return dict(row) if row else None

    def delete_subject(self, project_id: str, subject_id: str) -> int | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM subjects WHERE subject_id = ? AND project_id = ?", (subject_id, project_id),
            ).fetchone()
            if row is None:
                return None
            detached = connection.execute(
                "UPDATE sessions SET subject_id = NULL WHERE subject_id = ? AND project_id = ?",
                (subject_id, project_id),
            ).rowcount
            connection.execute("DELETE FROM subjects WHERE subject_id = ? AND project_id = ?", (subject_id, project_id))
        return int(detached)

    def insert_condition(self, values: tuple[Any, ...]) -> None:
        try:
            with self._connect() as connection:
                connection.execute("INSERT INTO conditions VALUES (?, ?, ?, ?, ?)", values)
        except sqlite3.IntegrityError as exc:
            raise PersistenceIntegrityError(str(exc), sqlite_errorcode=getattr(exc, "sqlite_errorcode", 0)) from exc

    def list_conditions(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM conditions WHERE project_id = ? ORDER BY code", (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_session(self, session_id: str, project_id: str, subject_id: str | None,
                       recording_id: str, condition_id: str | None, label: str,
                       created_at: str, age_at_recording_years: int | None) -> None:
        with self._connect() as connection:
            self.insert_session(connection, session_id, project_id, subject_id, recording_id,
                                condition_id, label, created_at, age_at_recording_years)
            self.touch_project_updated_at(connection, project_id, created_at)

    def list_sessions(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT s.*, u.local_code AS subject_code, COALESCE(u.name, '') AS subject_name, u.sex AS subject_sex
                   FROM sessions s LEFT JOIN subjects u ON u.subject_id = s.subject_id
                   WHERE s.project_id = ? AND s.trashed_at IS NULL ORDER BY s.created_at""",
                (project_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def project_recording_ids(self, project_id: str) -> set[str]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT DISTINCT recording_id FROM sessions WHERE project_id = ? AND trashed_at IS NULL", (project_id,),
            ).fetchall()
        return {str(row["recording_id"]) for row in rows}

    def rename_session(self, project_id: str, session_id: str, normalized_label: str, updated_at: str,
                       updater) -> dict[str, Any] | None:
        with self._connect() as connection:
            current = connection.execute(
                "SELECT subject_id FROM sessions WHERE session_id = ? AND project_id = ? AND trashed_at IS NULL",
                (session_id, project_id),
            ).fetchone()
            if current is None:
                return None
            updater(connection, current["subject_id"])
            result = connection.execute(
                "UPDATE sessions SET label = ? WHERE session_id = ? AND project_id = ? AND trashed_at IS NULL",
                (normalized_label, session_id, project_id),
            )
            if result.rowcount != 1:
                return None
            self.touch_project_updated_at(connection, project_id, updated_at)
            row = connection.execute(
                """SELECT s.*, u.local_code AS subject_code, COALESCE(u.name, '') AS subject_name, u.sex AS subject_sex
                   FROM sessions s LEFT JOIN subjects u ON u.subject_id = s.subject_id
                   WHERE s.session_id = ? AND s.project_id = ?""",
                (session_id, project_id),
            ).fetchone()
        return dict(row) if row else None

    def delete_imported_session(self, project_id: str, session_id: str, updated_at: str) -> tuple[str, str] | None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.recording_id, r.extension FROM sessions s
                   JOIN recordings r ON r.id = s.recording_id
                   WHERE s.session_id = ? AND s.project_id = ?""",
                (session_id, project_id),
            ).fetchone()
            if row is None:
                return None
            ext = str(row["extension"])
            if ext.casefold() in {".edf", ".bdf"}:
                connection.execute(
                    "DELETE FROM sessions WHERE session_id = ? AND project_id = ?", (session_id, project_id),
                )
                self.touch_project_updated_at(connection, project_id, updated_at)
            return str(row["recording_id"]), ext

    def has_project_value(self, table: str, identifier: str, value: str, project_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                f"SELECT 1 FROM {table} WHERE {identifier} = ? AND project_id = ?", (value, project_id),
            ).fetchone()
        return row is not None

    def recording_exists(self, recording_id: str) -> bool:
        with self._connect() as connection:
            return connection.execute("SELECT 1 FROM recordings WHERE id = ?", (recording_id,)).fetchone() is not None

    def lookup_recording_project_subject(self, recording_id: str) -> tuple[str | None, str | None]:
        try:
            with connect_database(self._database_path) as conn:
                row = conn.execute(
                    "SELECT project_id, subject_id FROM sessions WHERE recording_id = ? LIMIT 1",
                    (recording_id,),
                ).fetchone()
                if row:
                    return row["project_id"], row["subject_id"]
        except sqlite3.Error:
            pass
        return None, None

    # Transactional helpers accepting caller-owned sqlite3.Connection
    @staticmethod
    def project_exists(connection: sqlite3.Connection, project_id: str) -> bool:
        return connection.execute("SELECT 1 FROM projects WHERE project_id = ?", (project_id,)).fetchone() is not None

    @staticmethod
    def find_subject_in_project(connection: sqlite3.Connection, subject_id: str, project_id: str):
        return connection.execute(
            "SELECT subject_id FROM subjects WHERE subject_id = ? AND project_id = ?",
            (subject_id, project_id),
        ).fetchone()

    @staticmethod
    def find_subject_by_code(connection: sqlite3.Connection, project_id: str, code: str):
        return connection.execute(
            "SELECT subject_id, name, sex FROM subjects WHERE project_id = ? AND local_code = ?",
            (project_id, code),
        ).fetchone()

    @staticmethod
    def get_subject_local_code(connection: sqlite3.Connection, subject_id: str, project_id: str):
        return connection.execute(
            "SELECT local_code FROM subjects WHERE subject_id = ? AND project_id = ?",
            (subject_id, project_id),
        ).fetchone()

    @staticmethod
    def insert_subject(connection: sqlite3.Connection, subject_id: str, project_id: str,
                       local_code: str | None, created_at: str, name: str, sex: str | None) -> None:
        connection.execute(
            "INSERT INTO subjects(subject_id, project_id, local_code, created_at, name, sex) VALUES (?, ?, ?, ?, ?, ?)",
            (subject_id, project_id, local_code, created_at, name, sex),
        )

    @staticmethod
    def update_subject_name(connection: sqlite3.Connection, subject_id: str, name: str) -> None:
        connection.execute("UPDATE subjects SET name = ? WHERE subject_id = ?", (name, subject_id))

    @staticmethod
    def update_session_age(connection: sqlite3.Connection, session_id: str, age: int | None) -> None:
        connection.execute("UPDATE sessions SET age_at_recording_years = ? WHERE session_id = ?", (age, session_id))

    @staticmethod
    def update_session_subject(connection: sqlite3.Connection, session_id: str, subject_id: str | None) -> None:
        connection.execute("UPDATE sessions SET subject_id = ? WHERE session_id = ?", (subject_id, session_id))

    @staticmethod
    def insert_session(connection: sqlite3.Connection, session_id: str, project_id: str,
                       subject_id: str | None, recording_id: str, condition_id: str | None,
                       label: str, created_at: str, age_at_recording_years: int | None) -> None:
        connection.execute(
            "INSERT INTO sessions(session_id, project_id, subject_id, recording_id, condition_id, label, created_at, age_at_recording_years) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, project_id, subject_id, recording_id, condition_id, label, created_at, age_at_recording_years),
        )

    @staticmethod
    def touch_project_updated_at(connection: sqlite3.Connection, project_id: str, updated_at: str) -> None:
        connection.execute("UPDATE projects SET updated_at = ? WHERE project_id = ?", (updated_at, project_id))
