"""Atomic reset of rebuildable window records. No file or application side effects."""

from .dynamic_window import DynamicWindowRepository


TABLES = ("dynamic_analysis_subscriptions", "dynamic_analysis_attempts",
          "dynamic_analysis_windows", "dynamic_analysis_sessions")


def inspect_cache_counts(repository: DynamicWindowRepository) -> dict[str, int | bool]:
    """Read-only snapshot of idle status, window rows, and reusable completed runs."""
    with repository._connect() as connection:
        active = connection.execute(
            "SELECT 1 FROM analysis_runs WHERE status IN ('queued','running') LIMIT 1"
        ).fetchone()
        attempts_active = connection.execute(
            "SELECT 1 FROM dynamic_analysis_attempts WHERE state IN ('queued','running') LIMIT 1"
        ).fetchone()
        counts = {
            name: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for name, table in (
                ("subscriptions", "dynamic_analysis_subscriptions"),
                ("attempts", "dynamic_analysis_attempts"),
                ("windows", "dynamic_analysis_windows"),
                ("sessions", "dynamic_analysis_sessions"),
            )
        }
        reusable_runs = int(connection.execute(
            """SELECT COUNT(*) FROM analysis_runs
               WHERE status = 'completed'
                 AND run_id NOT IN (SELECT run_id FROM analysis_run_cache_invalidations)"""
        ).fetchone()[0])
    return {"busy": bool(active or attempts_active), **counts, "reusable_runs": reusable_runs}


def clear_idle_window_records(
    repository: DynamicWindowRepository,
    *,
    clear_dynamic_windows: bool = True,
    invalidate_run_reuse: bool = True,
) -> list[int] | None:
    """Return None if queued or running work prevents an exclusive maintenance transaction."""
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        active = connection.execute("SELECT 1 FROM analysis_runs WHERE status IN ('queued','running') LIMIT 1").fetchone()
        attempts = connection.execute("SELECT 1 FROM dynamic_analysis_attempts WHERE state IN ('queued','running') LIMIT 1").fetchone()
        if active or attempts:
            return None
        if clear_dynamic_windows:
            counts = [connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TABLES]
            for table in TABLES:
                connection.execute(f"DELETE FROM {table}")
        else:
            counts = [0, 0, 0, 0]
        if invalidate_run_reuse:
            invalidated = connection.execute("""INSERT OR IGNORE INTO analysis_run_cache_invalidations (run_id)
                SELECT run_id FROM analysis_runs WHERE status = 'completed'""").rowcount
        else:
            invalidated = 0
        counts.append(invalidated)
    return counts
