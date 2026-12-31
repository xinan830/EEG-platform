"""Recording lookup indexes, channel bindings and revision history."""

from __future__ import annotations

import sqlite3


def migration_029_recording_indexes(connection: sqlite3.Connection) -> None:
    connection.execute("CREATE INDEX IF NOT EXISTS idx_recordings_source_version ON recordings(source_sha256, import_version)")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_recordings_created ON recordings(created_at DESC)")


def migration_033_channel_history(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE recording_channel_history (
            recording_id TEXT NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
            revision INTEGER NOT NULL, replaced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            previous_json TEXT NOT NULL, PRIMARY KEY(recording_id, revision)
        )""")


def migration_023_recording_channel_bindings(connection: sqlite3.Connection) -> None:
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(recordings)")}
    for name in ("import_channel_configuration_snapshot_json", "import_channel_column_mapping_json"):
        if name not in columns:
            connection.execute(f"ALTER TABLE recordings ADD COLUMN {name} TEXT")


def migration_024_recording_montage_bindings(connection: sqlite3.Connection) -> None:
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(recordings)")}
    for name in ("import_acquisition_montage_snapshot_json", "import_montage_configuration_snapshot_json",
                 "import_montage_catalogue_snapshot_json"):
        if name not in columns:
            connection.execute(f"ALTER TABLE recordings ADD COLUMN {name} TEXT")
