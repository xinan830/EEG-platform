"""Keep historical Runs while disabling their automatic result reuse."""

import sqlite3


def migration_027_analysis_cache_invalidations(connection: sqlite3.Connection) -> None:
    connection.execute("""CREATE TABLE IF NOT EXISTS analysis_run_cache_invalidations (
        run_id TEXT PRIMARY KEY NOT NULL,
        FOREIGN KEY(run_id) REFERENCES analysis_runs(run_id) ON DELETE CASCADE)""")
