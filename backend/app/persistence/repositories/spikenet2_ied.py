"""SQLite repository for SpikeNet2 offline runs, candidate versions, events, and review history."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4

from app.persistence.database import connect_database
from app.persistence.repositories.spikenet2_ied_mappers import (
    row_to_event,
    row_to_run,
    row_to_version,
    utc_now,
    wrap_sqlite_error,
)


class SpikeNet2IedRepository:
    """Owns all SQLite persistence for offline SpikeNet2 IED review records."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = Path(database_path)

    def mark_interrupted_runs_failed(self) -> int:
        try:
            with connect_database(self._database_path) as conn:
                if not conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='spikenet2_runs'"
                ).fetchone():
                    return 0
                cur = conn.execute(
                    """UPDATE spikenet2_runs
                       SET status='failed', error_code='SPIKENET2_RUN_INTERRUPTED',
                           error_message='服务重启前扫描未完成，请重新发起扫描。', updated_at=?
                       WHERE status IN ('queued', 'running')""",
                    (utc_now(),),
                )
                conn.commit()
                return int(cur.rowcount or 0)
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def create_run(
        self, *, run_id: str, recording_id: str, requested_start_s: float | None,
        requested_end_s: float | None, actual_start_s: float | None, actual_end_s: float | None,
        actual_start_sample: int | None, actual_end_sample: int | None, inference_key: str,
        contract_version: str, model_version: str | None, onnx_sha256: str | None,
        quality_mask_version: str, source_sha256: str | None, original_sfreq_hz: float,
    ) -> dict[str, Any]:
        now = utc_now()
        try:
            with connect_database(self._database_path) as conn:
                conn.execute(
                    """INSERT INTO spikenet2_runs (
                        run_id, recording_id, status, progress,
                        requested_start_s, requested_end_s, actual_start_s, actual_end_s,
                        actual_start_sample, actual_end_sample, inference_key,
                        contract_version, model_version, onnx_sha256, quality_mask_version,
                        source_sha256, original_sfreq_hz, created_at, updated_at
                    ) VALUES (?, ?, 'queued', 0.0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (run_id, recording_id, requested_start_s, requested_end_s, actual_start_s,
                     actual_end_s, actual_start_sample, actual_end_sample, inference_key,
                     contract_version, model_version, onnx_sha256, quality_mask_version,
                     source_sha256, original_sfreq_hz, now, now),
                )
                row = conn.execute("SELECT * FROM spikenet2_runs WHERE run_id = ?", (run_id,)).fetchone()
                conn.commit()
                return row_to_run(row)
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def find_reusable_run(self, recording_id: str, inference_key: str) -> dict[str, Any] | None:
        try:
            with connect_database(self._database_path) as conn:
                row = conn.execute(
                    """SELECT * FROM spikenet2_runs
                       WHERE recording_id = ? AND inference_key = ?
                         AND status IN ('queued', 'running', 'completed')
                       ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END,
                                created_at DESC LIMIT 1""",
                    (recording_id, inference_key),
                ).fetchone()
                return row_to_run(row) if row is not None else None
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def get_run(self, recording_id: str, run_id: str) -> dict[str, Any] | None:
        try:
            with connect_database(self._database_path) as conn:
                row = conn.execute(
                    "SELECT * FROM spikenet2_runs WHERE recording_id = ? AND run_id = ?",
                    (recording_id, run_id),
                ).fetchone()
                return row_to_run(row) if row is not None else None
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def list_runs(self, recording_id: str) -> list[dict[str, Any]]:
        try:
            with connect_database(self._database_path) as conn:
                rows = conn.execute(
                    "SELECT * FROM spikenet2_runs WHERE recording_id = ? ORDER BY created_at DESC",
                    (recording_id,),
                ).fetchall()
                return [row_to_run(r) for r in rows]
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def update_run_progress(self, run_id: str, *, status: str, progress: float) -> bool:
        try:
            with connect_database(self._database_path) as conn:
                cur = conn.execute(
                    """UPDATE spikenet2_runs SET status = ?, progress = ?, updated_at = ?
                       WHERE run_id = ? AND status IN ('queued', 'running')""",
                    (status, max(0.0, min(1.0, float(progress))), utc_now(), run_id),
                )
                conn.commit()
                return bool(cur.rowcount)
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def fail_run(self, run_id: str, error_code: str, error_message: str) -> None:
        try:
            with connect_database(self._database_path) as conn:
                conn.execute(
                    """UPDATE spikenet2_runs
                       SET status='failed', error_code=?, error_message=?, updated_at=?
                       WHERE run_id = ? AND status IN ('queued', 'running')""",
                    (error_code, error_message, utc_now(), run_id),
                )
                conn.commit()
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def cancel_run(self, recording_id: str, run_id: str) -> dict[str, Any] | None:
        try:
            with connect_database(self._database_path) as conn:
                row = conn.execute(
                    "SELECT * FROM spikenet2_runs WHERE recording_id = ? AND run_id = ?",
                    (recording_id, run_id),
                ).fetchone()
                if row is None:
                    return None
                if row["status"] in {"queued", "running"}:
                    conn.execute(
                        "UPDATE spikenet2_runs SET status='cancelled', updated_at=? WHERE run_id = ?",
                        (utc_now(), run_id),
                    )
                    conn.commit()
                    row = conn.execute("SELECT * FROM spikenet2_runs WHERE run_id = ?", (run_id,)).fetchone()
                return row_to_run(row)
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def create_candidate_version_with_events(
        self, *, version_id: str, run_id: str, recording_id: str, rules_version: str,
        generation_threshold: float, merge_gap_s: float, max_suppressed_channels: int,
        valid_coverage_s: float, valid_coverage_min: float | None, events: list[dict[str, Any]],
        completion: tuple[int, int, dict[str, int]] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        try:
            with connect_database(self._database_path) as conn:
                if completion is not None:
                    valid, invalid, reasons = completion
                    updated = conn.execute(
                        """UPDATE spikenet2_runs SET status='completed', progress=1.0,
                           valid_window_count=?, invalid_window_count=?, valid_coverage_s=?,
                           excluded_reasons_json=?, updated_at=?
                           WHERE recording_id=? AND run_id=? AND status='running'""",
                        (valid, invalid, valid_coverage_s, json.dumps(reasons), now, recording_id, run_id),
                    )
                    if not updated.rowcount:
                        raise ValueError("扫描任务已失效")
                conn.execute(
                    """INSERT INTO spikenet2_candidate_versions (
                        version_id, run_id, recording_id, rules_version,
                        generation_threshold, merge_gap_s, max_suppressed_channels,
                        candidate_count, valid_coverage_s, valid_coverage_min, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (version_id, run_id, recording_id, rules_version, float(generation_threshold),
                     float(merge_gap_s), int(max_suppressed_channels), len(events),
                     float(valid_coverage_s), valid_coverage_min, now),
                )
                for ev in events:
                    conn.execute(
                        """INSERT INTO spikenet2_candidates (
                            event_id, version_id, run_id, recording_id, span_start_s, span_end_s,
                            representative_time_s, representative_window_index, peak_score,
                            window_count, review_status, review_revision, note, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, NULL, ?)""",
                        (ev.get("event_id") or f"evt_{uuid4().hex[:16]}", version_id, run_id,
                         recording_id, float(ev["span_start_s"]), float(ev["span_end_s"]),
                         float(ev["representative_time_s"]), int(ev["representative_window_index"]),
                         float(ev["peak_score"]), int(ev["window_count"]), now),
                    )
                row = conn.execute(
                    "SELECT * FROM spikenet2_candidate_versions WHERE version_id = ?", (version_id,)
                ).fetchone()
                conn.commit()
                return row_to_version(row, 0, 0)
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def _review_counts(self, conn: sqlite3.Connection, version_id: str) -> tuple[int, int]:
        rows = conn.execute(
            "SELECT review_status, COUNT(*) AS cnt FROM spikenet2_candidates WHERE version_id = ? GROUP BY review_status",
            (version_id,),
        ).fetchall()
        counts = {r["review_status"]: int(r["cnt"]) for r in rows}
        return counts.get("confirmed", 0), counts.get("excluded", 0)

    def get_candidate_version(self, recording_id: str, run_id: str, version_id: str | None = None) -> dict[str, Any] | None:
        try:
            with connect_database(self._database_path) as conn:
                if version_id:
                    row = conn.execute(
                        "SELECT * FROM spikenet2_candidate_versions WHERE recording_id = ? AND run_id = ? AND version_id = ?",
                        (recording_id, run_id, version_id),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT * FROM spikenet2_candidate_versions WHERE recording_id = ? AND run_id = ? ORDER BY created_at DESC LIMIT 1",
                        (recording_id, run_id),
                    ).fetchone()
                if row is None:
                    return None
                conf, excl = self._review_counts(conn, row["version_id"])
                return row_to_version(row, conf, excl)
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def query_candidates_page(
        self, recording_id: str, run_id: str, version_id: str, *,
        display_min_score: float | None = None, review_status: str | None = None,
        page: int = 1, page_size: int = 50,
    ) -> tuple[int, int, list[dict[str, Any]]]:
        where = ["recording_id = ?", "run_id = ?", "version_id = ?"]
        params: list[Any] = [recording_id, run_id, version_id]
        if display_min_score is not None:
            where.append("peak_score >= ?")
            params.append(float(display_min_score))
        if review_status is not None:
            where.append("review_status = ?")
            params.append(review_status)
        clause = " AND ".join(where)
        offset = (max(1, page) - 1) * max(1, page_size)
        try:
            with connect_database(self._database_path) as conn:
                total = int(conn.execute(
                    "SELECT COUNT(*) FROM spikenet2_candidates WHERE recording_id = ? AND run_id = ? AND version_id = ?",
                    (recording_id, run_id, version_id),
                ).fetchone()[0])
                filtered = int(conn.execute(f"SELECT COUNT(*) FROM spikenet2_candidates WHERE {clause}", tuple(params)).fetchone()[0])
                rows = conn.execute(
                    f"SELECT * FROM spikenet2_candidates WHERE {clause} ORDER BY span_start_s ASC, event_id ASC LIMIT ? OFFSET ?",
                    (*params, max(1, page_size), offset),
                ).fetchall()
                return total, filtered, [row_to_event(r) for r in rows]
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def list_all_candidates_for_export(
        self, recording_id: str, run_id: str, version_id: str, *, display_min_score: float | None = None,
    ) -> tuple[int, int, list[dict[str, Any]]]:
        return self.query_candidates_page(
            recording_id, run_id, version_id, display_min_score=display_min_score, page=1, page_size=1_000_000,
        )

    def get_candidate(self, recording_id: str, event_id: str) -> dict[str, Any] | None:
        try:
            with connect_database(self._database_path) as conn:
                row = conn.execute(
                    "SELECT * FROM spikenet2_candidates WHERE recording_id = ? AND event_id = ?",
                    (recording_id, event_id),
                ).fetchone()
                return row_to_event(row) if row is not None else None
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def patch_review(
        self, recording_id: str, event_id: str, *, expected_revision: int, status: str, note: str | None,
    ) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
        now = utc_now()
        try:
            with connect_database(self._database_path) as conn:
                if conn.execute(
                    "SELECT 1 FROM spikenet2_candidates WHERE recording_id = ? AND event_id = ?",
                    (recording_id, event_id),
                ).fetchone() is None:
                    return "not_found", None, None
                new_rev = expected_revision + 1
                cur = conn.execute(
                    """UPDATE spikenet2_candidates
                       SET review_status=?, note=?, review_revision=?, updated_at=?
                       WHERE recording_id=? AND event_id=? AND review_revision=?""",
                    (status, note, new_rev, now, recording_id, event_id, expected_revision),
                )
                if not cur.rowcount:
                    current = conn.execute(
                        "SELECT * FROM spikenet2_candidates WHERE recording_id = ? AND event_id = ?",
                        (recording_id, event_id),
                    ).fetchone()
                    return "conflict", row_to_event(current) if current else None, None
                conn.execute(
                    """INSERT INTO spikenet2_review_revisions
                       (event_id, recording_id, revision, status, note, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (event_id, recording_id, new_rev, status, note, now),
                )
                updated = conn.execute(
                    "SELECT * FROM spikenet2_candidates WHERE recording_id = ? AND event_id = ?",
                    (recording_id, event_id),
                ).fetchone()
                conn.commit()
                return "ok", row_to_event(updated), {
                    "event_id": event_id, "revision": new_rev,
                    "status": status, "note": note, "updated_at": now,
                }
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc

    def delete_recording_data(self, recording_id: str) -> None:
        try:
            with connect_database(self._database_path) as conn:
                for table in ("spikenet2_review_revisions", "spikenet2_candidates", "spikenet2_candidate_versions", "spikenet2_runs"):
                    conn.execute(f"DELETE FROM {table} WHERE recording_id = ?", (recording_id,))
                conn.commit()
        except sqlite3.Error as exc:
            raise wrap_sqlite_error(exc) from exc
