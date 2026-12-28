"""SQLite repository for local audit events."""

from __future__ import annotations

import json
from pathlib import Path

from app.persistence import connect_database


class AuditRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def insert_event(
        self,
        event_id: str,
        occurred_at: str,
        action: str,
        outcome: str,
        recording_id: str | None,
        session_id: str | None,
        request_id: str,
        actor_id: str | None,
        parameters_json: str,
    ) -> None:
        with connect_database(self._database_path) as connection:
            connection.execute(
                """INSERT INTO audit_events
                   (id, occurred_at, action, outcome, recording_id, session_id, request_id, actor_id, parameters_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (event_id, occurred_at, action, outcome, recording_id, session_id,
                 request_id, actor_id, parameters_json),
            )

    def list_events(self, recording_id: str | None = None, limit: int = 100) -> list[dict[str, object]]:
        bounded_limit = max(1, min(int(limit), 1000))
        query = "SELECT * FROM audit_events"
        values: list[object] = []
        if recording_id:
            query += " WHERE recording_id = ?"
            values.append(recording_id)
        query += " ORDER BY occurred_at DESC LIMIT ?"
        values.append(bounded_limit)
        with connect_database(self._database_path) as connection:
            rows = connection.execute(query, values).fetchall()
        return [{**dict(row), "parameters": json.loads(row["parameters_json"])} for row in rows]
