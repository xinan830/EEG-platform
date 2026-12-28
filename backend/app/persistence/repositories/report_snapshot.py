"""SQLite repository for review report snapshots."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.persistence import connect_database


class ReportSnapshotRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def insert(self, report_id: str, recording_id: str, title: str, created_at: str, payload_json: str) -> None:
        with connect_database(self._database_path) as connection:
            connection.execute(
                "INSERT INTO report_snapshots (id, recording_id, title, created_at, payload_json) VALUES (?, ?, ?, ?, ?)",
                (report_id, recording_id, title, created_at, payload_json),
            )

    def list_for_recording(self, recording_id: str) -> list[dict[str, object]]:
        with connect_database(self._database_path) as connection:
            rows = connection.execute(
                "SELECT id, recording_id, title, created_at, payload_json FROM report_snapshots WHERE recording_id = ? ORDER BY created_at DESC",
                (recording_id,),
            ).fetchall()
        return [self._serialize(row) for row in rows]

    def get(self, recording_id: str, report_id: str) -> dict[str, object] | None:
        with connect_database(self._database_path) as connection:
            row = connection.execute(
                "SELECT id, recording_id, title, created_at, payload_json FROM report_snapshots WHERE id = ? AND recording_id = ?",
                (report_id, recording_id),
            ).fetchone()
        return self._serialize(row) if row else None

    @staticmethod
    def _serialize(row: sqlite3.Row) -> dict[str, object]:
        result = dict(row)
        result["payload"] = json.loads(result.pop("payload_json"))
        return result
