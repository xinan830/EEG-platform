"""SQLite repository for immutable recording-bound analysis montage snapshots."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.persistence import connect_database


class AnalysisMontageSnapshotRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def save_batch(self, rows: list[tuple[Any, ...]]) -> None:
        with connect_database(self._database_path, foreign_keys=True) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany(
                "INSERT OR IGNORE INTO analysis_montage_snapshots VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            connection.commit()

    def get(self, recording_id: str, montage_id: str):
        with connect_database(self._database_path) as connection:
            return connection.execute(
                "SELECT * FROM analysis_montage_snapshots WHERE recording_id = ? AND snapshot_id = ?",
                (recording_id, montage_id),
            ).fetchone()

    def list_for_recording(self, recording_id: str) -> list:
        with connect_database(self._database_path) as connection:
            return connection.execute(
                "SELECT * FROM analysis_montage_snapshots WHERE recording_id = ? ORDER BY created_at, snapshot_id",
                (recording_id,),
            ).fetchall()
