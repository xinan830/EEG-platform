"""SQLite persistence for recording sources and channel metadata."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.models.recording import RecordingSummary
from app.persistence import connect_database
from app.persistence.database import PersistenceError
from app.persistence.repositories.project import ProjectRepository


class RecordingRepository:
    def __init__(self, database_path: Path):
        self._database_path = database_path

    def channel_revision(self, recording_id: str) -> int:
        with connect_database(self._database_path) as db:
            return db.execute("SELECT COALESCE(MAX(revision),0) FROM recording_channel_history "
                              "WHERE recording_id=?", (recording_id,)).fetchone()[0]

    def replace_channels(self, recording: RecordingSummary, revision: int) -> bool:
        with connect_database(self._database_path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT channels_json, canonical_channel_labels_json, channel_types_json, import_version,
                          import_channel_configuration_snapshot_json, import_channel_column_mapping_json
                   FROM recordings WHERE id=? AND source_sha256=? AND ?=(
                       SELECT COALESCE(MAX(revision),0) FROM recording_channel_history WHERE recording_id=?
                   )""", (recording.id, recording.source_sha256, revision, recording.id)).fetchone()
            if row is None:
                return False
            db.execute("INSERT INTO recording_channel_history(recording_id,revision,previous_json) VALUES(?,?,?)",
                       (recording.id, revision + 1, json.dumps(dict(row), ensure_ascii=False)))
            db.execute(
                """UPDATE recordings SET channels_json=?, canonical_channel_labels_json=?, channel_types_json=?,
                   import_version=?, import_channel_configuration_snapshot_json=?, import_channel_column_mapping_json=?
                   WHERE id=?""",
                (json.dumps(recording.channels), json.dumps(recording.canonical_channel_labels),
                 json.dumps(recording.channel_types), recording.import_version,
                 recording.import_channel_configuration_snapshot_json,
                 recording.import_channel_column_mapping_json, recording.id))
            return True

    def insert_source(self, recording: RecordingSummary) -> None:
        with connect_database(self._database_path) as connection:
            connection.execute(
                """INSERT INTO recordings (
                    id, original_name, stored_name, extension, created_at,
                    source_sha256, file_size_bytes, import_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    recording.id, recording.original_name, recording.stored_name,
                    recording.extension, recording.created_at, recording.source_sha256,
                    recording.file_size_bytes, recording.import_version,
                ),
            )

    def update_channels(self, recording_id: str, sfreq: float, duration_s: float,
                        raw_labels: list[str], canonical: list[str], channel_types: list[str],
                        channel_units: list[str], import_version: str) -> None:
        raw_labels_json = json.dumps(raw_labels, ensure_ascii=False)
        with connect_database(self._database_path) as connection:
            connection.execute(
                """UPDATE recordings SET sfreq = ?, duration_s = ?, channels_json = ?,
                   raw_channel_labels_json = ?, canonical_channel_labels_json = ?,
                   channel_types_json = ?, channel_units_json = ?, import_version = ?
                   WHERE id = ?""",
                (
                    sfreq, duration_s, raw_labels_json, raw_labels_json,
                    json.dumps(canonical, ensure_ascii=False),
                    json.dumps(channel_types, ensure_ascii=False),
                    json.dumps(channel_units, ensure_ascii=False),
                    import_version, recording_id,
                ),
            )

    @staticmethod
    def insert_with_metadata(connection: sqlite3.Connection, recording: RecordingSummary) -> None:
        """Insert the recording within the caller's publication transaction."""
        connection.execute(
            """INSERT INTO recordings (id, original_name, stored_name, extension, created_at, sfreq, duration_s,
               channels_json, source_sha256, file_size_bytes, raw_channel_labels_json, canonical_channel_labels_json,
               channel_types_json, channel_units_json, import_version,
               import_channel_configuration_snapshot_json, import_channel_column_mapping_json,
               import_acquisition_montage_snapshot_json, import_montage_configuration_snapshot_json,
               import_montage_catalogue_snapshot_json, import_physical_range_overrides_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                recording.id, recording.original_name, recording.stored_name, recording.extension,
                recording.created_at, recording.sfreq, recording.duration_s,
                json.dumps(recording.channels, ensure_ascii=False), recording.source_sha256, recording.file_size_bytes,
                json.dumps(recording.raw_channel_labels, ensure_ascii=False),
                json.dumps(recording.canonical_channel_labels, ensure_ascii=False),
                json.dumps(recording.channel_types, ensure_ascii=False),
                json.dumps(recording.channel_units, ensure_ascii=False), recording.import_version,
                recording.import_channel_configuration_snapshot_json, recording.import_channel_column_mapping_json,
                recording.import_acquisition_montage_snapshot_json, recording.import_montage_configuration_snapshot_json,
                recording.import_montage_catalogue_snapshot_json,
                recording.import_physical_range_overrides_json,
            ),
        )

    def register_wpf_source(self, recording: RecordingSummary) -> str:
        """Reuse a registered source by path or content and rebind a stale path."""
        lookup = """SELECT id, stored_name, source_sha256, import_version FROM recordings
                    WHERE (source_sha256 = ? AND import_version = ?) OR stored_name = ?"""
        identity = (recording.source_sha256, recording.import_version, recording.stored_name)
        with connect_database(self._database_path) as connection:
            existing = connection.execute(lookup, identity).fetchone()
            if existing is not None:
                stored_name = str(existing["stored_name"])
                if (stored_name.startswith(("wpf:", "wpf-montage:"))
                        and existing["source_sha256"] == recording.source_sha256
                        and existing["import_version"] == recording.import_version
                        and not Path(stored_name.partition(":")[2]).is_dir()):
                    connection.execute(
                        "UPDATE recordings SET stored_name = ?, original_name = ? WHERE id = ?",
                        (recording.stored_name, recording.original_name, existing["id"]),
                    )
                return str(existing["id"])
            try:
                self.insert_with_metadata(connection, recording)
            except sqlite3.IntegrityError:
                # A concurrent request may win between the SELECT and INSERT.
                existing = connection.execute(lookup, identity).fetchone()
                if existing is None:
                    raise
                return str(existing["id"])
        return recording.id

    def is_referenced(self, recording_id: str) -> bool:
        with connect_database(self._database_path) as connection:
            tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in ("sessions", "analyses", "analysis_runs", "event_markers", "report_snapshots",
                          "dynamic_analysis_sessions", "batch_run_items"):
                if table in tables and connection.execute(
                    f"SELECT 1 FROM {table} WHERE recording_id = ? LIMIT 1", (recording_id,)
                ).fetchone() is not None:
                    return True
        return False

    def list(self) -> list[RecordingSummary]:
        with connect_database(self._database_path) as connection:
            rows = connection.execute("SELECT * FROM recordings ORDER BY created_at DESC").fetchall()
        return [self._row_to_summary(row) for row in rows]

    def get(self, recording_id: str) -> RecordingSummary | None:
        with connect_database(self._database_path) as connection:
            row = connection.execute("SELECT * FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        return self._row_to_summary(row) if row is not None else None

    def list_incomplete_identity_rows(self) -> list[dict]:
        with connect_database(self._database_path) as connection:
            rows = connection.execute(
                """SELECT id, stored_name, channels_json, source_sha256, file_size_bytes,
                   raw_channel_labels_json, canonical_channel_labels_json,
                   channel_types_json, channel_units_json
                   FROM recordings
                   WHERE NULLIF(source_sha256, '') IS NULL OR file_size_bytes IS NULL
                      OR (COALESCE(channels_json, '[]') NOT IN ('', '[]') AND (
                          COALESCE(raw_channel_labels_json, '[]') IN ('', '[]')
                          OR COALESCE(canonical_channel_labels_json, '[]') IN ('', '[]')
                          OR COALESCE(channel_types_json, '[]') IN ('', '[]')
                          OR COALESCE(channel_units_json, '[]') IN ('', '[]')))"""
            ).fetchall()
        return [dict(row) for row in rows]

    def update_identity_backfill(self, updates: list[tuple]) -> None:
        if not updates:
            return
        with connect_database(self._database_path) as connection:
            connection.executemany(
                """UPDATE recordings SET source_sha256 = COALESCE(NULLIF(source_sha256, ''), ?),
                   file_size_bytes = COALESCE(file_size_bytes, ?), raw_channel_labels_json = ?,
                   canonical_channel_labels_json = ?, channel_types_json = ?, channel_units_json = ?
                   WHERE id = ?""",
                updates,
            )

    def publish_standalone(self, recording: RecordingSummary, check_cancelled) -> None:
        try:
            with connect_database(self._database_path, foreign_keys=True) as connection:
                self.insert_with_metadata(connection, recording)
                check_cancelled()
        except sqlite3.Error as exc:
            raise PersistenceError(
                str(exc),
                sqlite_errorcode=getattr(exc, "sqlite_errorcode", 0),
                is_integrity=isinstance(exc, sqlite3.IntegrityError),
            ) from exc

    def publish_project(
        self,
        recording: RecordingSummary,
        project_id: str,
        session_id: str,
        created_at: str,
        age_at_recording_years: int | None,
        validate_and_resolve,
        check_cancelled,
    ) -> str | None:
        try:
            with connect_database(self._database_path, foreign_keys=True) as connection:
                # Serialize subject lookup + insert so concurrent imports reuse the same code.
                connection.execute("BEGIN IMMEDIATE")
                check_cancelled()
                subject_id = validate_and_resolve(
                    connection,
                    ProjectRepository.project_exists(connection, project_id),
                )
                self.insert_with_metadata(connection, recording)
                ProjectRepository.insert_session(
                    connection, session_id, project_id, subject_id, recording.id,
                    None, "", created_at, age_at_recording_years,
                )
                ProjectRepository.touch_project_updated_at(connection, project_id, created_at)
                check_cancelled()
                return subject_id
        except sqlite3.Error as exc:
            raise PersistenceError(
                str(exc),
                sqlite_errorcode=getattr(exc, "sqlite_errorcode", 0),
                is_integrity=isinstance(exc, sqlite3.IntegrityError),
            ) from exc

    def delete(self, recording_id: str) -> None:
        with connect_database(self._database_path) as connection:
            connection.execute("DELETE FROM recording_channel_history WHERE recording_id = ?", (recording_id,))
            connection.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))

    @staticmethod
    def _row_to_summary(row: sqlite3.Row) -> RecordingSummary:
        return RecordingSummary(
            id=row["id"],
            original_name=row["original_name"],
            stored_name=row["stored_name"],
            extension=row["extension"],
            created_at=row["created_at"],
            sfreq=row["sfreq"],
            duration_s=row["duration_s"],
            channels=tuple(json.loads(row["channels_json"])),
            analysis_channels=(),
            source_sha256=row["source_sha256"],
            file_size_bytes=row["file_size_bytes"],
            raw_channel_labels=tuple(json.loads(row["raw_channel_labels_json"] or "[]")),
            canonical_channel_labels=tuple(json.loads(row["canonical_channel_labels_json"] or "[]")),
            channel_types=tuple(json.loads(row["channel_types_json"] or "[]")),
            channel_units=tuple(json.loads(row["channel_units_json"] or "[]")),
            import_version=row["import_version"],
            import_channel_configuration_snapshot_json=row["import_channel_configuration_snapshot_json"],
            import_channel_column_mapping_json=row["import_channel_column_mapping_json"],
            import_acquisition_montage_snapshot_json=row["import_acquisition_montage_snapshot_json"],
            import_montage_configuration_snapshot_json=row["import_montage_configuration_snapshot_json"],
            import_montage_catalogue_snapshot_json=row["import_montage_catalogue_snapshot_json"],
            import_physical_range_overrides_json=(row["import_physical_range_overrides_json"]
                                                   if "import_physical_range_overrides_json" in row.keys() else None),
        )
