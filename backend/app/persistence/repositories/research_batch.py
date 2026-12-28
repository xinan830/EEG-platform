"""SQLite repository for research batch jobs, inputs, and atomic item publication."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Callable

from app.persistence import connect_database


class ResearchBatchRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def connect(self) -> sqlite3.Connection:
        return connect_database(self._database_path)

    def ensure_tables(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS research_batch_jobs (
                    batch_id TEXT PRIMARY KEY,
                    recipe_version TEXT NOT NULL,
                    recipe_sha256 TEXT NOT NULL,
                    recipe_json TEXT NOT NULL,
                    total_requested INTEGER NOT NULL,
                    deduplicated_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS research_batch_items (
                    batch_id TEXT NOT NULL,
                    item_key TEXT NOT NULL,
                    recording_id TEXT NOT NULL,
                    anonymous_recording_key TEXT NOT NULL,
                    subject_key TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    condition_label TEXT NOT NULL,
                    window_key TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    input_digest TEXT NOT NULL,
                    recipe_version TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    failure_code TEXT,
                    failure_reason TEXT,
                    output_sha256 TEXT,
                    published_snapshot_id TEXT,
                    payload_json TEXT,
                    PRIMARY KEY (batch_id, item_key)
                )"""
            )
            conn.execute(
                """CREATE TABLE IF NOT EXISTS research_batch_inputs (
                    batch_id TEXT, item_key TEXT, entry_json TEXT NOT NULL, PRIMARY KEY(batch_id, item_key)
                )"""
            )
            conn.execute(
                "UPDATE research_batch_items SET status='failed', failure_code='INTERRUPTED' WHERE status='running'"
            )

    def create_batch(
        self,
        batch_id: str,
        recipe_version: str,
        recipe_sha: str,
        recipe_json: str,
        total_requested: int,
        dedup_count: int,
        created_at: str,
        jobs: list[tuple[Any, str]],
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO research_batch_jobs VALUES (?, ?, ?, ?, ?, ?, ?)",
                (batch_id, recipe_version, recipe_sha, recipe_json, total_requested, dedup_count, created_at),
            )
            for state, entry_json in jobs:
                conn.execute(
                    "INSERT INTO research_batch_inputs VALUES (?, ?, ?)",
                    (batch_id, state.item_key, entry_json),
                )
                self._upsert_item(conn, state, None)

    def cancel_batch(self, batch_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE research_batch_items SET status='cancelled', failure_code='CANCELLED', failure_reason='批次已取消' WHERE batch_id=? AND status IN ('queued','running')",
                (batch_id,),
            )

    def load_retryable(self, batch_id: str) -> tuple[str, list[dict[str, Any]]] | None:
        with self.connect() as conn:
            job = conn.execute(
                "SELECT recipe_json FROM research_batch_jobs WHERE batch_id=?", (batch_id,),
            ).fetchone()
            if job is None:
                return None
            rows = conn.execute(
                "SELECT i.*, x.entry_json FROM research_batch_items i JOIN research_batch_inputs x USING(batch_id,item_key) WHERE i.batch_id=? AND i.status IN ('failed','queued')",
                (batch_id,),
            ).fetchall()
        return str(job["recipe_json"]), [dict(r) for r in rows]

    def claim_running(self, batch_id: str, item_key: str) -> int | None:
        with self.connect() as conn:
            claimed = conn.execute(
                """UPDATE research_batch_items SET status='running',
                   attempt=attempt+CASE WHEN status='failed' THEN 1 ELSE 0 END,
                   failure_code=NULL, failure_reason=NULL
                   WHERE batch_id=? AND item_key=? AND status IN ('queued','failed')""",
                (batch_id, item_key),
            )
            if not claimed.rowcount:
                return None
            row = conn.execute(
                "SELECT attempt FROM research_batch_items WHERE batch_id=? AND item_key=?",
                (batch_id, item_key),
            ).fetchone()
        return int(row["attempt"]) if row is not None else None

    def claim_and_publish(
        self,
        running_state: Any,
        final_state: Any,
        payload: list[dict[str, Any]] | None,
        before_commit: Callable[[], None],
    ) -> bool:
        with self.connect() as conn:
            claimed = conn.execute(
                """UPDATE research_batch_items SET status=status
                   WHERE batch_id=? AND item_key=? AND attempt=? AND status='running'""",
                (running_state.batch_id, running_state.item_key, running_state.attempt),
            ).rowcount
            if not claimed:
                return False
            before_commit()
            self._upsert_item(conn, final_state, payload)
            return True

    def load_summary_records(self, batch_id: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[dict[str, Any]]] | None:
        with self.connect() as conn:
            job = conn.execute("SELECT * FROM research_batch_jobs WHERE batch_id=?", (batch_id,)).fetchone()
            if job is None:
                return None
            snapshots = {
                row["item_key"]: json.loads(row["entry_json"])
                for row in conn.execute(
                    "SELECT item_key,entry_json FROM research_batch_inputs WHERE batch_id=?", (batch_id,),
                )
            }
            rows = conn.execute(
                "SELECT * FROM research_batch_items WHERE batch_id=? ORDER BY subject_key, window_key, metric, item_key",
                (batch_id,),
            ).fetchall()
        return dict(job), snapshots, [dict(r) for r in rows]

    @staticmethod
    def _upsert_item(conn: sqlite3.Connection, st: Any, payload: list[dict[str, Any]] | None) -> None:
        conn.execute(
            """INSERT OR REPLACE INTO research_batch_items
               (batch_id, item_key, recording_id, anonymous_recording_key, subject_key, session_key,
                condition_label, window_key, metric, input_digest, recipe_version, attempt, status,
                failure_code, failure_reason, output_sha256, published_snapshot_id, payload_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (st.batch_id, st.item_key, st.recording_id, st.anonymous_recording_key, st.subject_key, st.session_key,
             st.condition_label, st.window_key, st.metric, st.input_digest, st.recipe_version, st.attempt, st.status,
             st.failure_code, st.failure_reason, st.output_sha256, st.published_snapshot_id,
             json.dumps(payload, ensure_ascii=False, sort_keys=True) if payload is not None else None),
        )
