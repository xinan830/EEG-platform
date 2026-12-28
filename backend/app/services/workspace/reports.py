"""阅图报告快照；只保存可追溯元数据，不复制原始 EEG 样本。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.core.config import DATABASE_PATH
from app.persistence import migrate_database
from app.persistence.repositories.report_snapshot import ReportSnapshotRepository


class ReportSnapshotService:
    def __init__(self, database_path: Path = DATABASE_PATH):
        self.database_path = Path(database_path)
        migrate_database(self.database_path)
        self._repo = ReportSnapshotRepository(self.database_path)

    def create(self, recording_id: str, title: str, payload: dict[str, object]) -> dict[str, object]:
        report_id = uuid4().hex
        created_at = datetime.now(timezone.utc).isoformat()
        self._repo.insert(
            report_id, recording_id, title, created_at,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
        )
        return {"id": report_id, "recording_id": recording_id, "title": title, "created_at": created_at, "payload": payload}

    def list_reports(self, recording_id: str) -> list[dict[str, object]]:
        return self._repo.list_for_recording(recording_id)

    def get(self, recording_id: str, report_id: str) -> dict[str, object] | None:
        return self._repo.get(recording_id, report_id)
