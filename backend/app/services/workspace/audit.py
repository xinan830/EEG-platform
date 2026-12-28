"""本地操作审计存储；不包含原始 EEG 样本或患者内容。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.core.config import DATABASE_PATH
from app.persistence import migrate_database
from app.persistence.repositories.audit import AuditRepository


class AuditService:
    def __init__(self, database_path: Path = DATABASE_PATH):
        self.database_path = Path(database_path)
        migrate_database(self.database_path)
        self._repo = AuditRepository(self.database_path)

    def record(self, action: str, request_id: str, *, outcome: str = "success", recording_id: str | None = None,
               session_id: str | None = None, actor_id: str | None = None, parameters: dict[str, object] | None = None) -> str:
        event_id = uuid4().hex
        payload = json.dumps(parameters or {}, ensure_ascii=False, sort_keys=True)
        self._repo.insert_event(
            event_id, datetime.now(timezone.utc).isoformat(), action, outcome,
            recording_id, session_id, str(request_id or "unknown"), actor_id, payload,
        )
        return event_id

    def list_events(self, recording_id: str | None = None, limit: int = 100) -> list[dict[str, object]]:
        return self._repo.list_events(recording_id=recording_id, limit=limit)
