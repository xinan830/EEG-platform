from contextlib import closing
import json
import sqlite3

import pytest

from app.persistence import migrate_database
from app.persistence.migrations import CURRENT_SCHEMA_VERSION
from app.persistence.repositories.run import RunRepository
from tests.test_run_queue import _queue, _request


@pytest.mark.parametrize("previous_version", [10, 11])
def test_old_schema_upgrade_preserves_run_and_request_identity(tmp_path, previous_version):
    queue, recording_id = _queue(tmp_path)
    run = queue.enqueue(_request(recording_id, "old-request"))
    final = queue.process_next()
    with closing(sqlite3.connect(queue.repository.database_path)) as connection:
        # Neither table existed in the schema being reconstructed.
        connection.execute("DROP TABLE recording_channel_history")
        connection.execute("DROP TABLE analysis_montage_snapshots")
        connection.execute("ALTER TABLE spikenet2_runs DROP COLUMN source_sha256")
        connection.execute("ALTER TABLE spikenet2_runs DROP COLUMN original_sfreq_hz")
        connection.execute("DROP TABLE run_request_keys")
        connection.execute("DROP INDEX IF EXISTS idx_sessions_project_trashed")
        connection.execute("ALTER TABLE analysis_runs DROP COLUMN execution_lane")
        connection.execute("ALTER TABLE sessions DROP COLUMN trashed_at")
        connection.execute("ALTER TABLE sessions DROP COLUMN age_at_recording_years")
        connection.execute("ALTER TABLE subjects DROP COLUMN sex")
        connection.execute("ALTER TABLE subjects DROP COLUMN name")
        if previous_version == 10:
            for column in ("progress_completed", "progress_total", "progress_stage", "progress_message"):
                connection.execute(f"ALTER TABLE analysis_runs DROP COLUMN {column}")
        connection.execute("UPDATE schema_metadata SET value = ? WHERE key = 'schema_version'", (str(previous_version),))
        connection.commit()
    assert migrate_database(queue.repository.database_path) == CURRENT_SCHEMA_VERSION
    repository = RunRepository(queue.repository.database_path)
    restored = repository.get(run.run_id)
    assert restored.result_summary == final.result_summary
    assert restored.config_sha256 == final.config_sha256
    assert repository.find_idempotency_key("old-request").run_id == run.run_id
    assert len(repository.list_artifacts(run.run_id)) == 1


def test_retired_faa_result_is_rejected_without_reexecution_or_mutation(tmp_path, monkeypatch):
    from app.services.analysis.results.analysis_provenance import serialize_analysis_run
    from app.services.analysis.results.current_algorithm_result import InvalidCurrentResultError
    queue, recording_id = _queue(tmp_path)
    run = queue.enqueue(_request(recording_id))
    final = queue.process_next()
    legacy_filters = {"operation": "continuous_preprocess_then_per_epoch_mean_removal",
                      "software_bandpass": [1, 50], "notch_hz": 50}
    with closing(sqlite3.connect(queue.repository.database_path)) as connection:
        connection.execute("""UPDATE analysis_runs SET analysis_type = 'official_algorithm',
                           scientific_version = 'official-faa-v1', definition_version = '1.0.0',
                           config_json = ?, filter_json = ? WHERE run_id = ?""",
                           (json.dumps({"algorithm_id": "faa", "mode": "static"}), json.dumps(legacy_filters), run.run_id))
        connection.commit()
    historical = queue.get(run.run_id)
    assert historical.scientific_version == "official-faa-v1"
    assert historical.definition_version == "1.0.0"
    assert historical.result_summary == final.result_summary
    artifacts = queue.list_artifacts(run.run_id)
    saved_arrays = [(queue.base.artifacts.root / item.relative_path).read_bytes() for item in artifacts]
    saved_database = queue.repository.database_path.read_bytes()

    def unexpected_execution(*args, **kwargs):
        pytest.fail("Unsupported result reads must not execute science or decode arrays")

    monkeypatch.setattr(queue, "process_next", unexpected_execution)
    monkeypatch.setattr(queue.base.artifacts, "read_npz", unexpected_execution)
    with pytest.raises(InvalidCurrentResultError, match="current official algorithm contract"):
        serialize_analysis_run(historical)

    assert queue.repository.database_path.read_bytes() == saved_database
    assert queue.get(run.run_id).model_dump() == historical.model_dump()
    assert historical.filters == legacy_filters
    assert [(queue.base.artifacts.root / item.relative_path).read_bytes() for item in artifacts] == saved_arrays


def test_backup_copy_migration_and_rollback_preserve_rows_and_integrity(tmp_path):
    import hashlib

    queue, recording_id = _queue(tmp_path)
    run = queue.enqueue(_request(recording_id, "backup-drill-req"))
    final = queue.process_next()
    db_path = queue.repository.database_path
    backup_path = tmp_path / "backup.sqlite3"
    with closing(sqlite3.connect(db_path)) as conn, closing(sqlite3.connect(backup_path)) as backup:
        conn.execute("ALTER TABLE spikenet2_runs DROP COLUMN source_sha256")
        conn.execute("ALTER TABLE spikenet2_runs DROP COLUMN original_sfreq_hz")
        conn.execute("DROP TABLE recording_channel_history")
        conn.execute("UPDATE schema_metadata SET value = '31' WHERE key = 'schema_version'")
        conn.commit()
        conn.backup(backup)
    backup_sha = hashlib.sha256(backup_path.read_bytes()).hexdigest()

    assert migrate_database(db_path) == CURRENT_SCHEMA_VERSION
    with closing(sqlite3.connect(db_path)) as conn:
        fk_issues = conn.execute("PRAGMA foreign_key_check").fetchall()
        assert fk_issues == []
        assert conn.execute("SELECT COUNT(*) FROM recording_channel_history").fetchone() == (0,)
        run_count = conn.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0]
        assert run_count == 1
    assert RunRepository(db_path).get(run.run_id).config_sha256 == final.config_sha256
    assert hashlib.sha256(backup_path.read_bytes()).hexdigest() == backup_sha

    request = _request(recording_id, "after-upgrade")
    request.config["time"]["start_s"] = 1
    added = queue.enqueue(request)
    assert queue.process_next().run_id == added.run_id
    # Restore alongside the upgraded database so new work remains recoverable.
    restored = tmp_path / "restored.sqlite3"
    with closing(sqlite3.connect(backup_path)) as backup, closing(sqlite3.connect(restored)) as old:
        backup.backup(old)
        assert old.execute("SELECT value FROM schema_metadata WHERE key='schema_version'").fetchone()[0] == "31"
        assert old.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not old.execute("PRAGMA table_info(recording_channel_history)").fetchall()
        assert old.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0] == 1
        assert old.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'").fetchone()
    assert hashlib.sha256(backup_path.read_bytes()).hexdigest() == backup_sha
    assert migrate_database(restored) == CURRENT_SCHEMA_VERSION
    recovered = RunRepository(restored)
    assert recovered.get(run.run_id).result_summary == final.result_summary
    assert recovered.get(run.run_id).scientific_version == final.scientific_version
    assert recovered.get(run.run_id).config_sha256 == final.config_sha256
    assert recovered.find_idempotency_key("backup-drill-req").run_id == run.run_id
    assert queue.repository.get(added.run_id).config_sha256 == added.config_sha256
    assert queue.repository.list_artifacts(added.run_id)
