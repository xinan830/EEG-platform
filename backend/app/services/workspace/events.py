"""录制文件人工事件标记的持久化服务。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.core.config import DATABASE_PATH
from app.persistence import migrate_database
from app.persistence.repositories.event_marker import EventMarkerRepository


class EventMarkerService:
    def __init__(self, database_path: Path = DATABASE_PATH):
        self.database_path = Path(database_path)
        migrate_database(self.database_path)
        self._repo = EventMarkerRepository(self.database_path)

    def create(self, recording_id: str, time_s: float, label: str, duration_s: float | None = None) -> dict[str, object]:
        marker_id = uuid4().hex
        created_at = datetime.now(timezone.utc).isoformat()
        self._repo.insert(marker_id, recording_id, time_s, label, duration_s, created_at)
        return {"id": marker_id, "recording_id": recording_id, "time_s": time_s, "label": label, "duration_s": duration_s, "created_at": created_at}

    def list_markers(self, recording_id: str) -> list[dict[str, object]]:
        return self._repo.list_for_recording(recording_id)

    def delete(self, recording_id: str, marker_id: str) -> bool:
        return self._repo.delete(recording_id, marker_id)
