"""SQLite repository for manual recording event markers."""

from __future__ import annotations

from pathlib import Path

from app.persistence import connect_database


class EventMarkerRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def insert(
        self,
        marker_id: str,
        recording_id: str,
        time_s: float,
        label: str,
        duration_s: float | None,
        created_at: str,
    ) -> None:
        with connect_database(self._database_path) as connection:
            connection.execute(
                "INSERT INTO event_markers (id, recording_id, time_s, label, duration_s, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (marker_id, recording_id, time_s, label, duration_s, created_at),
            )

    def list_for_recording(self, recording_id: str) -> list[dict[str, object]]:
        with connect_database(self._database_path) as connection:
            rows = connection.execute(
                "SELECT * FROM event_markers WHERE recording_id = ? ORDER BY time_s, created_at",
                (recording_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete(self, recording_id: str, marker_id: str) -> bool:
        with connect_database(self._database_path) as connection:
            cursor = connection.execute(
                "DELETE FROM event_markers WHERE id = ? AND recording_id = ?",
                (marker_id, recording_id),
            )
        return cursor.rowcount == 1
