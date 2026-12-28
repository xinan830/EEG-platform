"""SQLite repository for project-scoped batch runs and items."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.persistence import connect_database


class BatchRunRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def insert_batch(self, values: tuple[Any, ...]) -> None:
        with connect_database(self._database_path, foreign_keys=True) as connection:
            connection.execute(
                "INSERT INTO batch_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )

    def get_batch(self, batch_run_id: str) -> dict[str, Any] | None:
        with connect_database(self._database_path, foreign_keys=True) as connection:
            row = connection.execute(
                "SELECT * FROM batch_runs WHERE batch_run_id = ?", (batch_run_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def get_by_idempotency_key(self, key: str) -> dict[str, Any] | None:
        with connect_database(self._database_path, foreign_keys=True) as connection:
            row = connection.execute(
                "SELECT * FROM batch_runs WHERE idempotency_key = ?", (key,),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_items(self, batch_run_id: str) -> list[dict[str, Any]]:
        with connect_database(self._database_path, foreign_keys=True) as connection:
            rows = connection.execute(
                "SELECT * FROM batch_run_items WHERE batch_run_id = ? ORDER BY recording_id",
                (batch_run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_item(self, values: tuple[Any, ...]) -> None:
        with connect_database(self._database_path, foreign_keys=True) as connection:
            connection.execute(
                "INSERT OR REPLACE INTO batch_run_items VALUES (?, ?, ?, ?, ?)",
                values,
            )
