"""Additive SQLite migration adding per-project soft-delete support for sessions."""

from __future__ import annotations

import sqlite3


def migration_031_project_session_trash(connection: sqlite3.Connection) -> None:
    """Add nullable trashed_at column and project/trash lookup index to sessions."""
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(sessions)").fetchall()}
    if "trashed_at" not in columns:
        connection.execute("ALTER TABLE sessions ADD COLUMN trashed_at TEXT")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_sessions_project_trashed ON sessions (project_id, trashed_at)"
    )
