"""Ordered, transactional SQLite migrations for the local workstation."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from .database import connect_database
from .cache_maintenance_migration import migration_027_analysis_cache_invalidations
from .spikenet2_migration import migration_030_spikenet2_ied_review, migration_032_spikenet2_source
from .project_trash_migration import migration_031_project_session_trash
from .optional_subject_migration import migration_025_optional_subjects, migration_026_subject_demographics
from .analysis_montage_migration import migration_022_analysis_montage_snapshots
from .recording_channel_binding_migration import (
    migration_023_recording_channel_bindings, migration_024_recording_montage_bindings,
)
from .dynamic_identity_migration import migration_019_dynamic_resolved_identity
from .on_demand_migrations import migration_020_dynamic_producer_metadata
from .on_demand_migrations import (
    migration_014_on_demand_dynamic_windows,
    migration_015_dynamic_attempt_lease_index,
    migration_016_dynamic_attempt_fencing,
    migration_017_dynamic_window_generations,
    migration_018_dynamic_manifest_integrity,
    migration_021_repair_dynamic_producer_metadata,
)


MigrationAction = Callable[[sqlite3.Connection], None]


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    apply: MigrationAction


def _column_names(connection: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


def _add_column(connection: sqlite3.Connection, table: str, declaration: str) -> None:
    column = declaration.split(maxsplit=1)[0]
    if column not in _column_names(connection, table):
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {declaration}")


def _migration_001_legacy_tables(connection: sqlite3.Connection) -> None:
    statements = (
        """CREATE TABLE IF NOT EXISTS recordings (
            id TEXT PRIMARY KEY,
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL UNIQUE,
            extension TEXT NOT NULL,
            created_at TEXT NOT NULL,
            sfreq REAL,
            duration_s REAL,
            channels_json TEXT NOT NULL DEFAULT '[]',
            mapping_json TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS analyses (
            analysis_id TEXT PRIMARY KEY,
            recording_id TEXT NOT NULL,
            status TEXT NOT NULL,
            result_json TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS audit_events (
            id TEXT PRIMARY KEY,
            occurred_at TEXT NOT NULL,
            action TEXT NOT NULL,
            outcome TEXT NOT NULL,
            recording_id TEXT,
            session_id TEXT,
            request_id TEXT NOT NULL,
            actor_id TEXT,
            parameters_json TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS event_markers (
            id TEXT PRIMARY KEY,
            recording_id TEXT NOT NULL,
            time_s REAL NOT NULL,
            label TEXT NOT NULL,
            duration_s REAL,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS report_snapshots (
            id TEXT PRIMARY KEY,
            recording_id TEXT NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        )""",
    )
    for statement in statements:
        connection.execute(statement)


def _migration_002_recording_identity(connection: sqlite3.Connection) -> None:
    additions = (
        "source_sha256 TEXT",
        "file_size_bytes INTEGER",
        "raw_channel_labels_json TEXT NOT NULL DEFAULT '[]'",
        "canonical_channel_labels_json TEXT NOT NULL DEFAULT '[]'",
        "channel_types_json TEXT NOT NULL DEFAULT '[]'",
        "channel_units_json TEXT NOT NULL DEFAULT '[]'",
        "import_version TEXT NOT NULL DEFAULT 'legacy-unversioned'",
    )
    for declaration in additions:
        _add_column(connection, "recordings", declaration)


def _migration_003_run_foundation(connection: sqlite3.Connection) -> None:
    statements = (
        """CREATE TABLE IF NOT EXISTS analysis_runs (
            run_id TEXT PRIMARY KEY,
            recording_id TEXT NOT NULL,
            analysis_type TEXT NOT NULL,
            status TEXT NOT NULL,
            definition_id TEXT,
            definition_version TEXT,
            scientific_version TEXT NOT NULL,
            implementation_version TEXT NOT NULL,
            config_json TEXT NOT NULL,
            config_sha256 TEXT NOT NULL,
            cache_key TEXT NOT NULL,
            requested_range_json TEXT NOT NULL,
            actual_range_json TEXT,
            channel_mapping_json TEXT NOT NULL,
            reference_json TEXT NOT NULL,
            filter_json TEXT NOT NULL,
            window_json TEXT NOT NULL,
            quality_rules_json TEXT NOT NULL,
            environment_json TEXT NOT NULL,
            result_summary_json TEXT,
            error_json TEXT,
            is_preview INTEGER NOT NULL DEFAULT 0,
            reused_from_run_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT
        )""",
        """CREATE INDEX IF NOT EXISTS idx_analysis_runs_recording_created
            ON analysis_runs(recording_id, created_at DESC)""",
        """CREATE INDEX IF NOT EXISTS idx_analysis_runs_cache
            ON analysis_runs(cache_key, status)""",
        """CREATE TABLE IF NOT EXISTS run_artifacts (
            artifact_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            relative_path TEXT NOT NULL UNIQUE,
            media_type TEXT NOT NULL,
            byte_size INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            unit TEXT,
            shape_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(run_id) REFERENCES analysis_runs(run_id)
        )""",
        """CREATE INDEX IF NOT EXISTS idx_run_artifacts_run ON run_artifacts(run_id, created_at)""",
        """CREATE TABLE IF NOT EXISTS validation_runs (
            validation_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            subject_run_id TEXT,
            algorithm_id TEXT,
            algorithm_version TEXT,
            dataset_identity_json TEXT NOT NULL,
            config_sha256 TEXT NOT NULL,
            tolerances_json TEXT NOT NULL,
            expected_summary_json TEXT,
            actual_summary_json TEXT,
            max_absolute_error REAL,
            max_relative_error REAL,
            point_count INTEGER NOT NULL DEFAULT 0,
            passed_point_count INTEGER NOT NULL DEFAULT 0,
            pass_rate REAL,
            passed INTEGER,
            environment_json TEXT NOT NULL,
            error_json TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT
        )""",
        """CREATE INDEX IF NOT EXISTS idx_validation_runs_created
            ON validation_runs(created_at DESC)""",
    )
    for statement in statements:
        connection.execute(statement)


def _migration_004_algorithm_definitions(connection: sqlite3.Connection) -> None:
    statements = (
        """CREATE TABLE IF NOT EXISTS algorithm_definitions (
            definition_id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL,
            status TEXT NOT NULL, description TEXT NOT NULL, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS algorithm_definition_versions (
            version_id TEXT PRIMARY KEY, definition_id TEXT NOT NULL, semver TEXT NOT NULL,
            state TEXT NOT NULL, graph_json TEXT NOT NULL, parameter_schema_json TEXT NOT NULL,
            inputs_json TEXT NOT NULL, outputs_json TEXT NOT NULL, units_json TEXT NOT NULL,
            quality_rules_json TEXT NOT NULL, references_json TEXT NOT NULL, digest_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL, published_at TEXT,
            UNIQUE(definition_id, semver), UNIQUE(definition_id, digest_sha256),
            FOREIGN KEY(definition_id) REFERENCES algorithm_definitions(definition_id))""",
        "CREATE INDEX IF NOT EXISTS idx_algorithm_definitions_updated ON algorithm_definitions(updated_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_algorithm_versions_definition ON algorithm_definition_versions(definition_id, created_at DESC)",
    )
    for statement in statements:
        connection.execute(statement)


def _migration_005_research_projects(connection: sqlite3.Connection) -> None:
    statements = (
        """CREATE TABLE IF NOT EXISTS projects (
            project_id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS subjects (
            subject_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, local_code TEXT NOT NULL,
            created_at TEXT NOT NULL, UNIQUE(project_id, local_code),
            FOREIGN KEY(project_id) REFERENCES projects(project_id))""",
        """CREATE TABLE IF NOT EXISTS conditions (
            condition_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, code TEXT NOT NULL,
            label TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id, code),
            FOREIGN KEY(project_id) REFERENCES projects(project_id))""",
        """CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, subject_id TEXT NOT NULL,
            recording_id TEXT NOT NULL, condition_id TEXT, label TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY(project_id) REFERENCES projects(project_id),
            FOREIGN KEY(subject_id) REFERENCES subjects(subject_id),
            FOREIGN KEY(condition_id) REFERENCES conditions(condition_id),
            FOREIGN KEY(recording_id) REFERENCES recordings(id))""",
        "CREATE INDEX IF NOT EXISTS idx_subjects_project ON subjects(project_id, local_code)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_recording ON sessions(recording_id)",
    )
    for statement in statements:
        connection.execute(statement)


def _migration_006_persistent_run_queue(connection: sqlite3.Connection) -> None:
    additions = (
        "project_id TEXT",
        "batch_run_id TEXT",
        "idempotency_key TEXT",
        "parent_run_id TEXT",
        "cancel_requested INTEGER NOT NULL DEFAULT 0",
    )
    for declaration in additions:
        _add_column(connection, "analysis_runs", declaration)
    statements = (
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_analysis_runs_idempotency ON analysis_runs(idempotency_key) WHERE idempotency_key IS NOT NULL",
        "CREATE INDEX IF NOT EXISTS idx_analysis_runs_queue ON analysis_runs(status, created_at)",
        """CREATE TABLE IF NOT EXISTS batch_runs (
            batch_run_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, analysis_type TEXT NOT NULL,
            definition_id TEXT, definition_version TEXT, config_json TEXT NOT NULL,
            config_sha256 TEXT NOT NULL, idempotency_key TEXT UNIQUE, status TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            FOREIGN KEY(project_id) REFERENCES projects(project_id))""",
        """CREATE TABLE IF NOT EXISTS batch_run_items (
            batch_run_id TEXT NOT NULL, recording_id TEXT NOT NULL, run_id TEXT,
            outcome TEXT NOT NULL, error_code TEXT,
            PRIMARY KEY(batch_run_id, recording_id),
            FOREIGN KEY(batch_run_id) REFERENCES batch_runs(batch_run_id),
            FOREIGN KEY(run_id) REFERENCES analysis_runs(run_id))""",
        "CREATE INDEX IF NOT EXISTS idx_batch_items_run ON batch_run_items(run_id)",
    )
    for statement in statements:
        connection.execute(statement)


def _migration_007_validation_evidence(connection: sqlite3.Connection) -> None:
    """Keep derived validation vectors separate from source EEG samples."""
    _add_column(connection, "validation_runs", "evidence_json TEXT")


def _migration_008_retire_active_recording_mapping(connection: sqlite3.Connection) -> None:
    """Clear obsolete recording-wide role mappings after Run snapshots exist."""
    if "mapping_json" in _column_names(connection, "recordings"):
        connection.execute("UPDATE recordings SET mapping_json = NULL")


def _migration_009_algorithm_parameter_presets(connection: sqlite3.Connection) -> None:
    connection.execute(
        """CREATE TABLE IF NOT EXISTS algorithm_parameter_presets (
            preset_id TEXT PRIMARY KEY,
            algorithm_id TEXT NOT NULL,
            scientific_version TEXT NOT NULL,
            name TEXT NOT NULL,
            config_json TEXT NOT NULL,
            config_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(algorithm_id, scientific_version, name)
        )"""
    )
    connection.execute(
        """CREATE INDEX IF NOT EXISTS idx_algorithm_presets_algorithm
           ON algorithm_parameter_presets(algorithm_id, scientific_version, updated_at DESC)"""
    )


def _migration_010_remove_retired_user_algorithm_data(connection: sqlite3.Connection) -> None:
    """Delete test-era user-algorithm data while preserving raw recordings."""
    connection.execute(
        """DELETE FROM run_artifacts
           WHERE run_id IN (
               SELECT run_id FROM analysis_runs
               WHERE analysis_type IN ('definition_metric', 'definition_preview')
                  OR is_preview = 1
           )"""
    )
    connection.execute(
        """DELETE FROM analysis_runs
           WHERE analysis_type IN ('definition_metric', 'definition_preview')
              OR is_preview = 1"""
    )
    connection.execute(
        """DELETE FROM algorithm_definition_versions
           WHERE definition_id IN (
               SELECT definition_id FROM algorithm_definitions WHERE owner = 'local-user'
           )"""
    )
    connection.execute("DELETE FROM algorithm_definitions WHERE owner = 'local-user'")
    connection.execute("DROP TABLE IF EXISTS analyses")


def _migration_011_run_progress(connection: sqlite3.Connection) -> None:
    """Persist bounded execution progress without changing scientific output."""
    for declaration in (
        "progress_completed INTEGER NOT NULL DEFAULT 0",
        "progress_total INTEGER",
        "progress_stage TEXT",
        "progress_message TEXT",
    ):
        _add_column(connection, "analysis_runs", declaration)


def _migration_012_run_lanes(connection: sqlite3.Connection) -> None:
    # Kept separate so databases already migrated to progress v11 get lanes.
    _add_column(connection, "analysis_runs", "execution_lane TEXT NOT NULL DEFAULT 'interactive'")
    connection.execute("UPDATE analysis_runs SET execution_lane = 'batch' WHERE batch_run_id IS NOT NULL OR json_extract(config_json, '$.mode') = 'dynamic'")


def _migration_013_run_request_keys(connection: sqlite3.Connection) -> None:
    connection.execute("""CREATE TABLE IF NOT EXISTS run_request_keys (
        request_key TEXT PRIMARY KEY, run_id TEXT NOT NULL,
        FOREIGN KEY(run_id) REFERENCES analysis_runs(run_id))""")
    connection.execute("INSERT OR IGNORE INTO run_request_keys SELECT idempotency_key, run_id FROM analysis_runs WHERE idempotency_key IS NOT NULL")


def _migration_029_recording_indexes(connection: sqlite3.Connection) -> None:
    connection.execute("CREATE INDEX IF NOT EXISTS idx_recordings_source_version ON recordings(source_sha256, import_version)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_recordings_created ON recordings(created_at DESC)")


MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "legacy-tables", _migration_001_legacy_tables),
    Migration(2, "recording-identity", _migration_002_recording_identity),
    Migration(3, "run-foundation", _migration_003_run_foundation),
    Migration(4, "algorithm-definitions", _migration_004_algorithm_definitions),
    Migration(5, "research-projects", _migration_005_research_projects),
    Migration(6, "persistent-run-queue", _migration_006_persistent_run_queue),
    Migration(7, "validation-evidence", _migration_007_validation_evidence),
    Migration(8, "retire-active-recording-mapping", _migration_008_retire_active_recording_mapping),
    Migration(9, "algorithm-parameter-presets", _migration_009_algorithm_parameter_presets),
    Migration(10, "remove-retired-user-algorithm-data", _migration_010_remove_retired_user_algorithm_data),
    Migration(11, "run-progress", _migration_011_run_progress),
    Migration(12, "run-lanes", _migration_012_run_lanes),
    Migration(13, "run-request-keys", _migration_013_run_request_keys),
    Migration(14, "on-demand-dynamic-windows", migration_014_on_demand_dynamic_windows),
    Migration(15, "on-demand-attempt-lease-index", migration_015_dynamic_attempt_lease_index),
    Migration(16, "on-demand-attempt-fencing", migration_016_dynamic_attempt_fencing),
    Migration(17, "on-demand-window-generations", migration_017_dynamic_window_generations),
    Migration(18, "on-demand-manifest-integrity", migration_018_dynamic_manifest_integrity),
    Migration(19, "on-demand-resolved-identity", migration_019_dynamic_resolved_identity),
    Migration(20, "dynamic-producer-metadata", migration_020_dynamic_producer_metadata),
    Migration(21, "repair-dynamic-producer-metadata", migration_021_repair_dynamic_producer_metadata),
    Migration(22, "analysis-montage-snapshots", migration_022_analysis_montage_snapshots),
    Migration(23, "recording-channel-bindings", migration_023_recording_channel_bindings),
    Migration(24, "recording-montage-bindings", migration_024_recording_montage_bindings),
    Migration(25, "optional-recording-subjects", migration_025_optional_subjects),
    Migration(26, "subject-demographics", migration_026_subject_demographics),
    Migration(27, "analysis-cache-invalidations", migration_027_analysis_cache_invalidations),
    Migration(28, "recording-physical-range-overrides", lambda connection: _add_column(
        connection, "recordings", "import_physical_range_overrides_json TEXT")),
    Migration(29, "recording-lookup-indexes", _migration_029_recording_indexes),
    Migration(30, "spikenet2-ied-review", migration_030_spikenet2_ied_review),
    Migration(31, "project-session-trash", migration_031_project_session_trash),
    Migration(32, "spikenet2-source", migration_032_spikenet2_source),
)
CURRENT_SCHEMA_VERSION = MIGRATIONS[-1].version


def _connect(database_path: Path) -> sqlite3.Connection:
    return connect_database(database_path, foreign_keys=True, autocommit=True)


def _schema_version(connection: sqlite3.Connection) -> int:
    row = connection.execute("SELECT value FROM schema_metadata WHERE key='schema_version'").fetchone()
    return int(row[0]) if row else 0


def get_schema_version(database_path: Path) -> int:
    path = Path(database_path)
    if not path.exists():
        return 0
    with _connect(path) as connection:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_metadata'").fetchone():
            return 0
        return _schema_version(connection)


def migrate_database(
    database_path: Path,
    migrations: Sequence[Migration] = MIGRATIONS,
) -> int:
    """Apply pending migrations one transaction at a time and return the version."""
    path = Path(database_path)
    connection = _connect(path)
    try:
        connection.execute("CREATE TABLE IF NOT EXISTS schema_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        current = _schema_version(connection)
        if not current:
            connection.execute("INSERT OR IGNORE INTO schema_metadata (key, value) VALUES ('schema_version', '0')")
        for migration in sorted(migrations, key=lambda item: item.version):
            if migration.version <= current:
                continue
            connection.execute("BEGIN IMMEDIATE")
            try:
                # A concurrent startup may have migrated this file while we waited.
                current = _schema_version(connection)
                if migration.version <= current:
                    connection.execute("COMMIT")
                    continue
                migration.apply(connection)
                connection.execute(
                    "UPDATE schema_metadata SET value = ? WHERE key = 'schema_version'",
                    (str(migration.version),),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
            current = migration.version
        return current
    finally:
        connection.close()
