"""Single-transaction SQLite helpers for batch full-run window publication."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from app.persistence.clock import utc_now


@dataclass(frozen=True)
class ClaimedFullWindow:
    index: int
    window_id: str
    generation: int
    start_sample: int
    end_sample: int
    attempt_id: str
    lease_token: str


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def claim_full_windows_batch(
    repository: Any,
    *,
    session_id: str,
    run_id: str,
    worker_id: str,
    expiry_text: str,
    window_bounds: list[tuple[int, int, int, float, float]],
) -> list[ClaimedFullWindow]:
    """Ensure and claim all publishable windows for one full Run in a single transaction."""
    now = utc_now()
    claimed: list[ClaimedFullWindow] = []
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing_rows = connection.execute(
            """SELECT w.window_id, w.generation, w.start_sample, w.end_sample, w.state
               FROM dynamic_analysis_windows w
               WHERE w.session_id = ?
                 AND w.generation = (
                     SELECT MAX(w2.generation) FROM dynamic_analysis_windows w2
                     WHERE w2.session_id = w.session_id
                       AND w2.start_sample = w.start_sample AND w2.end_sample = w.end_sample
                 )""",
            (session_id,),
        ).fetchall()
        existing_by_range = {
            (int(row["start_sample"]), int(row["end_sample"])): row for row in existing_rows
        }
        active_attempts = {
            row["window_id"]: row
            for row in connection.execute(
                """SELECT a.* FROM dynamic_analysis_attempts a
                   JOIN dynamic_analysis_windows w ON w.window_id = a.window_id
                   WHERE w.session_id = ? AND a.state IN ('queued', 'running')""",
                (session_id,),
            ).fetchall()
        }

        for index, start_sample, end_sample, start_s, end_s in window_bounds:
            existing = existing_by_range.get((start_sample, end_sample))
            if existing is not None:
                if existing["state"] in {"ready", "rejected", "unavailable", "failed", "cancelled"}:
                    continue
                window_id = str(existing["window_id"])
                generation = int(existing["generation"])
                attempt = active_attempts.get(window_id)
                if attempt is not None:
                    if attempt["producer_mode"] != "full" or attempt["producer_owner_id"] != run_id:
                        continue
                    if attempt["state"] != "queued":
                        continue
                    token = uuid4().hex
                    connection.execute(
                        """UPDATE dynamic_analysis_attempts
                           SET state = 'running', worker_id = ?, lease_token = ?, lease_expires_at = ?,
                               heartbeat_at = ?, updated_at = ?
                           WHERE attempt_id = ? AND state = 'queued'""",
                        (worker_id, token, expiry_text, now, now, attempt["attempt_id"]),
                    )
                    claimed.append(ClaimedFullWindow(
                        index, window_id, generation, start_sample, end_sample, str(attempt["attempt_id"]), token,
                    ))
                    continue
            else:
                window_id = uuid4().hex
                generation = 0
                connection.execute(
                    """INSERT INTO dynamic_analysis_windows(
                        window_id, session_id, generation, start_sample, end_sample, start_s, end_s,
                        state, quality, created_at, updated_at
                    ) VALUES (?, ?, 0, ?, ?, ?, ?, 'queued', 'pending', ?, ?)""",
                    (window_id, session_id, start_sample, end_sample, start_s, end_s, now, now),
                )

            attempt_id = uuid4().hex
            token = uuid4().hex
            connection.execute(
                """INSERT INTO dynamic_analysis_attempts(
                    attempt_id, window_id, request_id, state, worker_id, lease_token, lease_expires_at,
                    heartbeat_at, created_at, updated_at, producer_mode, producer_owner_id, priority
                ) VALUES (?, ?, ?, 'running', ?, ?, ?, ?, ?, ?, 'full', ?, 10)""",
                (attempt_id, window_id, f"full:{run_id}:{window_id}", worker_id, token, expiry_text,
                 now, now, now, run_id),
            )
            claimed.append(ClaimedFullWindow(
                index, window_id, generation, start_sample, end_sample, attempt_id, token,
            ))
    return claimed


def commit_full_windows_batch(
    repository: Any,
    *,
    worker_id: str,
    publications: list[tuple[ClaimedFullWindow, str, str, dict[str, Any] | None, str, str | None]],
) -> int:
    """Commit all written full-run dynamic window artifacts in a single SQLite transaction."""
    if not publications:
        return 0
    now = utc_now()
    published = 0
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        for item, state, quality, failure, artifact_id, manifest_sha256 in publications:
            updated = connection.execute(
                """UPDATE dynamic_analysis_attempts
                   SET state = 'succeeded', error_json = NULL, lease_expires_at = NULL, updated_at = ?
                   WHERE attempt_id = ? AND state = 'running' AND worker_id = ? AND lease_token = ?
                     AND lease_expires_at > ?""",
                (now, item.attempt_id, worker_id, item.lease_token, now),
            ).rowcount
            if not updated:
                continue
            connection.execute(
                """UPDATE dynamic_analysis_windows
                   SET state = ?, quality = ?, failure_json = ?, result_artifact_id = ?,
                       result_manifest_sha256 = ?, updated_at = ?, completed_at = ?
                   WHERE window_id = ?""",
                (state, quality, _json(failure) if failure else None, artifact_id, manifest_sha256,
                 now, now, item.window_id),
            )
            published += 1
    return published


def heartbeat_full_windows_batch(
    repository: Any,
    *,
    worker_id: str,
    leases: list[ClaimedFullWindow],
    expiry_text: str,
) -> int:
    """Extend only still-live leases owned by this publisher in one transaction."""
    if not leases:
        return 0
    now = utc_now()
    updated = 0
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        for item in leases:
            updated += connection.execute(
                """UPDATE dynamic_analysis_attempts
                   SET lease_expires_at = ?, heartbeat_at = ?, updated_at = ?
                   WHERE attempt_id = ? AND state = 'running' AND worker_id = ? AND lease_token = ?
                     AND lease_expires_at > ?""",
                (expiry_text, now, now, item.attempt_id, worker_id, item.lease_token, now),
            ).rowcount
    return updated


def fail_claimed_full_windows(
    repository: Any,
    *,
    worker_id: str,
    failed_item: ClaimedFullWindow,
    failure: dict[str, Any],
    remaining_items: list[ClaimedFullWindow],
) -> None:
    """Mark the failing window failed and release all remaining claimed attempts atomically."""
    now = utc_now()
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        failed = connection.execute(
            """UPDATE dynamic_analysis_attempts
               SET state = 'failed', error_json = ?, lease_expires_at = NULL, updated_at = ?
               WHERE attempt_id = ? AND state = 'running' AND worker_id = ? AND lease_token = ?""",
            (_json(failure), now, failed_item.attempt_id, worker_id, failed_item.lease_token),
        ).rowcount
        if failed:
            connection.execute(
                """UPDATE dynamic_analysis_windows
                   SET state = 'failed', quality = 'failed', failure_json = ?, updated_at = ?, completed_at = ?
                   WHERE window_id = ? AND state IN ('queued', 'preparing_source', 'computing_window')""",
                (_json(failure), now, now, failed_item.window_id),
            )
        for item in remaining_items:
            if item.attempt_id == failed_item.attempt_id:
                continue
            connection.execute(
                """UPDATE dynamic_analysis_attempts
                   SET state = 'cancelled', lease_expires_at = NULL, updated_at = ?
                   WHERE attempt_id = ? AND state = 'running' AND worker_id = ? AND lease_token = ?""",
                (now, item.attempt_id, worker_id, item.lease_token),
            )
