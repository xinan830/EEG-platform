"""SQLite persistence for analysis runs, artifacts, and validation evidence."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pydantic_core

from app.core.config import DATABASE_PATH
from app.models.run import AnalysisRun, RunArtifact, RunStatus, StructuredRunError, ValidationRun
from app.persistence import connect_database, migrate_database
from app.persistence.clock import utc_now


def _json(value: Any) -> str:
    try:
        raw = pydantic_core.to_json(value, inf_nan_mode="constants")
        if b"NaN" not in raw and b"Infinity" not in raw:
            return raw.decode("utf-8")
    except (TypeError, ValueError):
        pass
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


def _loads(value: str | None, default: Any = None) -> Any:
    return json.loads(value) if value is not None else default


class RunRepository:
    def __init__(self, database_path: Path = DATABASE_PATH):
        self.database_path = Path(database_path)
        migrate_database(self.database_path)

    def _connect(self) -> sqlite3.Connection:
        return connect_database(self.database_path, foreign_keys=True)

    def create(self, run: AnalysisRun, *, deduplicate: bool = False) -> AnalysisRun:
        values = run.model_dump(mode="json")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if deduplicate:
                if run.idempotency_key:
                    row = connection.execute("SELECT r.* FROM analysis_runs r JOIN run_request_keys k ON k.run_id = r.run_id WHERE k.request_key = ?",
                                             (run.idempotency_key,)).fetchone()
                    if row is not None:
                        existing = self._run(row)
                        if (existing.recording_id, existing.analysis_type, existing.config_sha256,
                            existing.project_id, existing.batch_run_id) != (
                            run.recording_id, run.analysis_type, run.config_sha256,
                            run.project_id, run.batch_run_id):
                            raise ValueError("幂等键已用于不同的分析配置，请使用新的请求键。")
                        return existing
                row = connection.execute(
                    """SELECT * FROM analysis_runs WHERE recording_id = ? AND analysis_type = ?
                       AND cache_key = ? AND project_id IS ? AND batch_run_id IS ?
                       AND status IN ('queued', 'running') ORDER BY created_at LIMIT 1""",
                    (run.recording_id, run.analysis_type, run.cache_key, run.project_id, run.batch_run_id),
                ).fetchone()
                if row is not None:
                    if run.idempotency_key:
                        connection.execute("INSERT INTO run_request_keys (request_key, run_id) VALUES (?, ?)",
                                           (run.idempotency_key, row["run_id"]))
                    return self._run(row)
            connection.execute(
                """INSERT INTO analysis_runs (
                    run_id, recording_id, analysis_type, status, definition_id, definition_version,
                    scientific_version, implementation_version, config_json, config_sha256, cache_key,
                    requested_range_json, actual_range_json, channel_mapping_json, reference_json,
                    filter_json, window_json, quality_rules_json, environment_json, result_summary_json,
                    error_json, is_preview, reused_from_run_id, created_at, updated_at, started_at, completed_at
                    , project_id, batch_run_id, idempotency_key, parent_run_id, cancel_requested,
                    progress_completed, progress_total, progress_stage, progress_message, execution_lane
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run.run_id, run.recording_id, run.analysis_type, run.status.value,
                    run.definition_id, run.definition_version, run.scientific_version,
                    run.implementation_version, _json(values["config"]), run.config_sha256,
                    run.cache_key, _json(values["requested_range"]),
                    _json(values["actual_range"]) if values["actual_range"] is not None else None,
                    _json(values["channel_mapping"]), _json(values["reference"]),
                    _json(values["filters"]), _json(values["window"]),
                    _json(values["quality_rules"]), _json(values["environment"]),
                    _json(values["result_summary"]) if values["result_summary"] is not None else None,
                    _json(values["error"]) if values["error"] is not None else None,
                    int(run.is_preview), run.reused_from_run_id, run.created_at, run.updated_at,
                    run.started_at, run.completed_at, run.project_id, run.batch_run_id,
                    run.idempotency_key, run.parent_run_id, int(run.cancel_requested),
                    run.progress_completed, run.progress_total, run.progress_stage, run.progress_message,
                    run.execution_lane,
                ),
            )
            if run.idempotency_key:
                connection.execute("INSERT INTO run_request_keys (request_key, run_id) VALUES (?, ?)",
                                   (run.idempotency_key, run.run_id))
        return run

    def get(self, run_id: str) -> AnalysisRun | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM analysis_runs WHERE run_id = ?", (run_id,)).fetchone()
        return self._run(row) if row else None

    def get_status_stamp(self, run_id: str) -> tuple[str, str] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT status, updated_at FROM analysis_runs WHERE run_id = ?", (run_id,),
            ).fetchone()
        return (str(row["status"]), str(row["updated_at"])) if row else None

    def list(self, recording_id: str | None = None, limit: int = 100) -> list[AnalysisRun]:
        bounded = max(1, min(int(limit), 1000))
        query = "SELECT * FROM analysis_runs"
        values: list[Any] = []
        if recording_id:
            query += " WHERE recording_id = ?"
            values.append(recording_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        values.append(bounded)
        with self._connect() as connection:
            rows = connection.execute(query, values).fetchall()
        return [self._run(row) for row in rows]

    def find_completed_cache(self, cache_key: str, project_id: str | None = None) -> AnalysisRun | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM analysis_runs WHERE cache_key = ? AND status = 'completed' "
                "AND project_id IS ? AND NOT EXISTS (SELECT 1 FROM analysis_run_cache_invalidations i "
                "WHERE i.run_id = analysis_runs.run_id) ORDER BY completed_at DESC LIMIT 1",
                (cache_key, project_id),
            ).fetchone()
        return self._run(row) if row else None

    def find_idempotency_key(self, idempotency_key: str) -> AnalysisRun | None:
        with self._connect() as connection:
            row = connection.execute("SELECT r.* FROM analysis_runs r JOIN run_request_keys k ON k.run_id = r.run_id WHERE k.request_key = ?", (idempotency_key,)).fetchone()
        return self._run(row) if row else None

    def claim_next_queued(self, lane: str | None = None) -> AnalysisRun | None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if lane is not None and lane not in {"interactive", "batch"}:
                raise ValueError("unknown execution lane")
            lane_filter = "" if lane is None else " AND execution_lane = ?"
            row = connection.execute(
                "SELECT run_id FROM analysis_runs WHERE status = 'queued' "
                "AND NOT (analysis_type = 'official_algorithm' "
                "AND json_extract(config_json, '$.algorithm_id') GLOB 'tnk_*')"
                + lane_filter + " ORDER BY created_at, run_id LIMIT 1",
                () if lane is None else (lane,),
            ).fetchone()
            if row is None:
                connection.execute("COMMIT")
                return None
            now = utc_now()
            updated = connection.execute(
                "UPDATE analysis_runs SET status = 'running', updated_at = ?, started_at = ? WHERE run_id = ? AND status = 'queued'",
                (now, now, row["run_id"]),
            ).rowcount
            connection.execute("COMMIT")
        return self.get(str(row["run_id"])) if updated else None

    def request_cancel(self, run_id: str) -> AnalysisRun:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT status FROM analysis_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise KeyError("run not found")
            if row["status"] not in {"queued", "running"}:
                raise ValueError(f"run in {row['status']} state cannot be cancelled")
            now = utc_now()
            connection.execute(
                """UPDATE analysis_runs SET cancel_requested = 1, updated_at = ?,
                   status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END,
                   completed_at = CASE WHEN status = 'queued' THEN ? ELSE completed_at END
                   WHERE run_id = ?""", (now, now, run_id))
        updated = self.get(run_id)
        assert updated is not None
        return updated

    def update_progress(self, run_id: str, completed: int, total: int | None = None, *,
                        stage: str | None = None, message: str | None = None) -> AnalysisRun:
        current = self.get(run_id)
        if current is None:
            raise KeyError("run not found")
        bounded_total = None if total is None else max(0, int(total))
        bounded_completed = max(0, int(completed))
        if bounded_total is not None:
            bounded_completed = min(bounded_completed, bounded_total)
        with self._connect() as connection:
            connection.execute(
                """UPDATE analysis_runs SET progress_completed = ?, progress_total = COALESCE(?, progress_total),
                   progress_stage = COALESCE(?, progress_stage), progress_message = COALESCE(?, progress_message),
                   updated_at = ? WHERE run_id = ? AND status IN ('queued', 'running')""",
                (bounded_completed, bounded_total, stage, message, utc_now(), run_id),
            )
        updated = self.get(run_id)
        assert updated is not None
        return updated

    def recover_interrupted(self) -> int:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = utc_now()
            count = connection.execute(
                "UPDATE analysis_runs SET status = 'interrupted', updated_at = ? WHERE status = 'running' "
                "AND NOT (analysis_type = 'official_algorithm' "
                "AND json_extract(config_json, '$.algorithm_id') GLOB 'tnk_*')",
                (now,),
            ).rowcount
            connection.execute(
                "UPDATE analysis_runs SET status = 'queued', updated_at = ? WHERE status = 'interrupted' "
                "AND NOT (analysis_type = 'official_algorithm' "
                "AND json_extract(config_json, '$.algorithm_id') GLOB 'tnk_*')",
                (now,),
            )
            connection.execute("COMMIT")
        return int(count)

    def update_status(self, run_id: str, status: RunStatus, *, actual_range: dict[str, float] | None = None,
                      result_summary: dict[str, Any] | None = None, error: StructuredRunError | None = None,
                      reused_from_run_id: str | None = None) -> AnalysisRun:
        allowed = {
            RunStatus.QUEUED: {RunStatus.RUNNING, RunStatus.CANCELLED, RunStatus.FAILED},
            RunStatus.RUNNING: {RunStatus.COMPLETED, RunStatus.GATE_FAILED, RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.INTERRUPTED},
            RunStatus.INTERRUPTED: {RunStatus.QUEUED, RunStatus.CANCELLED},
        }
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM analysis_runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise KeyError("run not found")
            current = self._run(row)
            if status not in allowed.get(current.status, set()):
                raise ValueError(f"invalid run transition: {current.status.value} -> {status.value}")
            # Cancellation accepted before this transaction wins over completion.
            if current.cancel_requested and status in {RunStatus.COMPLETED, RunStatus.GATE_FAILED, RunStatus.FAILED}:
                status, result_summary, error, reused_from_run_id = RunStatus.CANCELLED, None, None, None
            now = utc_now()
            started_at = now if status is RunStatus.RUNNING else current.started_at
            completed_at = now if status not in {RunStatus.QUEUED, RunStatus.RUNNING} else None
            connection.execute(
                """UPDATE analysis_runs SET status = ?, updated_at = ?, started_at = ?, completed_at = ?,
                   actual_range_json = COALESCE(?, actual_range_json), result_summary_json = COALESCE(?, result_summary_json),
                   error_json = ?, reused_from_run_id = COALESCE(?, reused_from_run_id) WHERE run_id = ?""",
                (status.value, now, started_at, completed_at, _json(actual_range) if actual_range is not None else None,
                 _json(result_summary) if result_summary is not None else None,
                 _json(error.model_dump(mode="json")) if error else None, reused_from_run_id, run_id),
            )
        return current.model_copy(update={
            "status": status,
            "updated_at": now,
            "started_at": started_at,
            "completed_at": completed_at,
            "actual_range": actual_range if actual_range is not None else current.actual_range,
            "result_summary": result_summary if result_summary is not None else current.result_summary,
            "error": error,
            "reused_from_run_id": reused_from_run_id if reused_from_run_id is not None else current.reused_from_run_id,
        })

    def add_artifact(self, artifact: RunArtifact) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO run_artifacts
                   (artifact_id, run_id, kind, relative_path, media_type, byte_size, sha256, unit, shape_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (artifact.artifact_id, artifact.run_id, artifact.kind, artifact.relative_path, artifact.media_type,
                 artifact.byte_size, artifact.sha256, artifact.unit, _json(artifact.shape), artifact.created_at),
            )

    def list_artifacts(self, run_id: str) -> list[RunArtifact]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM run_artifacts WHERE run_id = ? ORDER BY created_at", (run_id,)).fetchall()
        return [RunArtifact(artifact_id=row["artifact_id"], run_id=row["run_id"], kind=row["kind"],
                            relative_path=row["relative_path"], media_type=row["media_type"], byte_size=row["byte_size"],
                            sha256=row["sha256"], unit=row["unit"], shape=_loads(row["shape_json"], {}), created_at=row["created_at"])
                for row in rows]

    def remove_artifact(self, artifact_id: str, run_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM run_artifacts WHERE artifact_id = ? AND run_id = ?",
                               (artifact_id, run_id))

    @staticmethod
    def _run(row: sqlite3.Row) -> AnalysisRun:
        return AnalysisRun(
            run_id=row["run_id"], recording_id=row["recording_id"], analysis_type=row["analysis_type"], status=RunStatus(row["status"]),
            definition_id=row["definition_id"], definition_version=row["definition_version"], scientific_version=row["scientific_version"],
            implementation_version=row["implementation_version"], config=_loads(row["config_json"], {}), config_sha256=row["config_sha256"],
            cache_key=row["cache_key"], requested_range=_loads(row["requested_range_json"], {}), actual_range=_loads(row["actual_range_json"]),
            channel_mapping=_loads(row["channel_mapping_json"], {}), reference=_loads(row["reference_json"], {}), filters=_loads(row["filter_json"], {}),
            window=_loads(row["window_json"], {}), quality_rules=_loads(row["quality_rules_json"], {}), environment=_loads(row["environment_json"], {}),
            result_summary=_loads(row["result_summary_json"]), error=StructuredRunError(**_loads(row["error_json"])) if row["error_json"] else None,
            is_preview=bool(row["is_preview"]), reused_from_run_id=row["reused_from_run_id"], project_id=row["project_id"],
            batch_run_id=row["batch_run_id"], idempotency_key=row["idempotency_key"], parent_run_id=row["parent_run_id"],
            cancel_requested=bool(row["cancel_requested"]), created_at=row["created_at"], updated_at=row["updated_at"],
            started_at=row["started_at"], completed_at=row["completed_at"],
            progress_completed=int(row["progress_completed"] or 0), progress_total=row["progress_total"],
            progress_stage=row["progress_stage"], progress_message=row["progress_message"],
            execution_lane=row["execution_lane"],
            execution_mode="full",
        )


class ValidationRepository:
    def __init__(self, database_path: Path = DATABASE_PATH):
        self.database_path = Path(database_path)
        migrate_database(self.database_path)

    def _connect(self) -> sqlite3.Connection:
        return connect_database(self.database_path)

    def create(self, validation: ValidationRun) -> None:
        values = validation.model_dump(mode="json")
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO validation_runs (
                   validation_id, kind, status, subject_run_id, algorithm_id, algorithm_version, dataset_identity_json,
                   config_sha256, tolerances_json, expected_summary_json, actual_summary_json, max_absolute_error,
                   max_relative_error, point_count, passed_point_count, pass_rate, passed, environment_json,
                   evidence_json, error_json, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (validation.validation_id, validation.kind, validation.status, validation.subject_run_id, validation.algorithm_id,
                 validation.algorithm_version, _json(values["dataset_identity"]), validation.config_sha256, _json(values["tolerances"]),
                 _json(values["expected_summary"]) if values["expected_summary"] is not None else None,
                 _json(values["actual_summary"]) if values["actual_summary"] is not None else None,
                 validation.max_absolute_error, validation.max_relative_error, validation.point_count, validation.passed_point_count,
                 validation.pass_rate, int(validation.passed) if validation.passed is not None else None, _json(values["environment"]),
                 _json(values["evidence"]) if values["evidence"] is not None else None,
                 _json(values["error"]) if values["error"] is not None else None, validation.created_at, validation.completed_at),
            )

    def get(self, validation_id: str) -> ValidationRun | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM validation_runs WHERE validation_id = ?", (validation_id,)).fetchone()
        return self._validation(row) if row else None

    def list(self, limit: int = 100) -> list[ValidationRun]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM validation_runs ORDER BY created_at DESC LIMIT ?", (max(1, min(int(limit), 1000)),)).fetchall()
        return [self._validation(row) for row in rows]

    @staticmethod
    def _validation(row: sqlite3.Row) -> ValidationRun:
        return ValidationRun(
            validation_id=row["validation_id"], kind=row["kind"], status=row["status"], subject_run_id=row["subject_run_id"],
            algorithm_id=row["algorithm_id"], algorithm_version=row["algorithm_version"], dataset_identity=_loads(row["dataset_identity_json"], {}),
            config_sha256=row["config_sha256"], tolerances=_loads(row["tolerances_json"], {}), expected_summary=_loads(row["expected_summary_json"]),
            actual_summary=_loads(row["actual_summary_json"]), max_absolute_error=row["max_absolute_error"], max_relative_error=row["max_relative_error"],
            point_count=row["point_count"], passed_point_count=row["passed_point_count"], pass_rate=row["pass_rate"],
            passed=bool(row["passed"]) if row["passed"] is not None else None, environment=_loads(row["environment_json"], {}),
            evidence=_loads(row["evidence_json"]), error=StructuredRunError(**_loads(row["error_json"])) if row["error_json"] else None,
            created_at=row["created_at"], completed_at=row["completed_at"],
        )
