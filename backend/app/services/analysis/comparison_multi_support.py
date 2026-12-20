"""Export & SQLite identity registry helpers for multi-window comparison (G3)."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sqlite3
from typing import Any

from app.models.comparison_multi import (
    IdentityCorrectionRequest,
    IdentityCorrectionResponse,
    MULTI_COMPARISON_RULE_VERSION,
    MultiWindowEntryDto,
    MultiWindowMetricSummaryDto,
)
from app.persistence import connect_database


class RecordingIdentityRegistry:
    """Audited anonymous subject/session/recording registry keeping identity corrections immutable."""

    def __init__(self, database_path: Path) -> None:
        self._db_path = Path(database_path)
        with self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS recording_identity_registry (
                    recording_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    subject_key TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    identity_version INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS recording_identity_corrections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recording_id TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    subject_key TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL,
                    identity_version INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    verified_by TEXT NOT NULL,
                    recorded_at TEXT NOT NULL
                )"""
            )

    def _connect(self) -> sqlite3.Connection:
        return connect_database(self._db_path)

    def record_correction(self, req: IdentityCorrectionRequest, source_sha256: str) -> IdentityCorrectionResponse:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT identity_version FROM recording_identity_registry WHERE recording_id = ?",
                (req.recording_id,),
            ).fetchone()
            next_ver = (int(row["identity_version"]) + 1) if row else 1
            conn.execute(
                """INSERT INTO recording_identity_registry
                   (recording_id, project_id, subject_key, session_key, source_sha256, identity_version, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(recording_id) DO UPDATE SET
                   project_id=excluded.project_id, subject_key=excluded.subject_key,
                   session_key=excluded.session_key, source_sha256=excluded.source_sha256,
                   identity_version=excluded.identity_version, updated_at=excluded.updated_at""",
                (req.recording_id, req.project_id, req.subject_key, req.session_key, source_sha256, next_ver, now),
            )
            conn.execute(
                """INSERT INTO recording_identity_corrections
                   (recording_id, project_id, subject_key, session_key, source_sha256, identity_version, reason, verified_by, recorded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (req.recording_id, req.project_id, req.subject_key, req.session_key, source_sha256, next_ver, req.reason, req.verified_by, now),
            )
        return IdentityCorrectionResponse(
            recording_id=req.recording_id,
            subject_key=req.subject_key,
            session_key=req.session_key,
            identity_version=next_ver,
            source_sha256_prefix=source_sha256[:12],
            recorded_at=now,
        )

    def get(self, recording_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT project_id, subject_key, session_key, source_sha256, identity_version FROM recording_identity_registry WHERE recording_id = ?",
                (recording_id,),
            ).fetchone()
        return dict(row) if row else None


def build_multi_window_exports(
    cmp_id: str,
    mode: str,
    entries: list[MultiWindowEntryDto],
    summaries: list[MultiWindowMetricSummaryDto],
    digest: str,
) -> tuple[str, str, str]:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["comparison_id", "metric", "pairing_mode", "n_valid_a", "mean_a", "median_a", "sample_std_a",
                "n_valid_b", "mean_b", "median_b", "sample_std_b", "delta_mean", "delta_median", "delta_sample_std", "unit", "delta_unit", "status", "reasons"])
    for s in summaries:
        w.writerow([cmp_id, s.metric, mode, s.n_valid_a, s.mean_a, s.median_a, s.sample_std_a,
                    s.n_valid_b, s.mean_b, s.median_b, s.sample_std_b, s.delta_mean, s.delta_median, s.delta_sample_std,
                    s.unit, s.delta_unit, s.status, ";".join(s.reasons)])
    csv_text = buf.getvalue()
    sidecar = {
        "comparison_id": cmp_id,
        "rule_version": MULTI_COMPARISON_RULE_VERSION,
        "preview_digest": digest,
        "pairing_mode": mode,
        "window_count": len(entries),
        "windows": [e.model_dump(mode="json") for e in entries],
        "csv_sha256": hashlib.sha256(csv_text.encode("utf-8")).hexdigest(),
    }
    sidecar_text = json.dumps(sidecar, ensure_ascii=False, indent=2, sort_keys=True)
    return csv_text, sidecar_text, hashlib.sha256((csv_text + sidecar_text).encode("utf-8")).hexdigest()
