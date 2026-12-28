"""Atomic reset of rebuildable window records. No file or application side effects."""

from .dynamic_window import DynamicWindowRepository


TABLES = ("dynamic_analysis_subscriptions", "dynamic_analysis_attempts",
          "dynamic_analysis_windows", "dynamic_analysis_sessions")


def clear_idle_window_records(repository: DynamicWindowRepository) -> list[int] | None:
    """Return None if queued or running work prevents an exclusive maintenance transaction."""
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        active = connection.execute("SELECT 1 FROM analysis_runs WHERE status IN ('queued','running') LIMIT 1").fetchone()
        attempts = connection.execute("SELECT 1 FROM dynamic_analysis_attempts WHERE state IN ('queued','running') LIMIT 1").fetchone()
        if active or attempts:
            return None
        counts = [connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in TABLES]
        for table in TABLES:
            connection.execute(f"DELETE FROM {table}")
        invalidated = connection.execute("""INSERT OR IGNORE INTO analysis_run_cache_invalidations (run_id)
            SELECT run_id FROM analysis_runs WHERE status = 'completed'""").rowcount
        counts.append(invalidated)
    return counts
