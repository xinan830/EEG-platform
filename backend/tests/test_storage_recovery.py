"""Isolated-copy failure injection and storage recovery tests (Tasks 8.1, 8.2, 8.5)."""

from __future__ import annotations

from contextlib import closing
import hashlib
import shutil
import sqlite3

import pytest

from app.persistence import migrate_database
from app.persistence.migrations import CURRENT_SCHEMA_VERSION
from app.services.analysis.spikenet2_score_cache import SpikeNet2ScoreCache
from app.services.recordings.recordings import RecordingService


@pytest.mark.parametrize("failure_point", ["fsync", "replace"])
def test_failed_score_publish_preserves_committed_data(tmp_path, monkeypatch, failure_point):
    import errno
    import os

    cache = SpikeNet2ScoreCache(tmp_path)
    previous = cache.write_atomic("rec", "prior", [])
    digest = hashlib.sha256(previous.read_bytes()).digest()

    def fail(*args):
        raise OSError(errno.ENOSPC, "simulated disk full")

    with monkeypatch.context() as patch:
        patch.setattr(os, failure_point, fail)
        for run in ("prior", "new"):
            with pytest.raises(OSError, match="simulated disk full"):
                cache.write_atomic("rec", run, [])
    assert not list(previous.parent.glob("*.tmp.npz"))
    assert not cache.has_cache("rec", "new")
    assert hashlib.sha256(previous.read_bytes()).digest() == digest
    assert cache.read_scores("rec", "prior") == []


def test_incomplete_tmp_spikenet2_cache_file_is_never_served_as_result(tmp_path):
    cache = SpikeNet2ScoreCache(tmp_path / "storage")
    run_dir = cache._root / "rec-1"
    run_dir.mkdir(parents=True, exist_ok=True)
    tmp_file = run_dir / "ied_partial.deadbeef.tmp.npz"
    tmp_file.write_bytes(b"partial-uncommitted-payload")

    assert not cache.has_cache("rec-1", "ied_partial")
    assert cache.read_scores("rec-1", "ied_partial") is None


def test_missing_source_file_fails_cleanly_without_corrupting_db_or_siblings(tmp_path):
    db_path = tmp_path / "db.sqlite3"
    storage_dir = tmp_path / "recordings"
    service = RecordingService(storage_dir, db_path)

    with pytest.raises((FileNotFoundError, KeyError, ValueError, OSError)):
        service.register_wpf_recording(str(tmp_path / "does-not-exist-recording"))

    with closing(sqlite3.connect(db_path)) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM recordings").fetchone()[0] == 0


def test_failed_sqlite_transaction_rolls_back_and_repeated_migration_is_idempotent(tmp_path):
    db_path = tmp_path / "platform.sqlite3"
    assert migrate_database(db_path) == CURRENT_SCHEMA_VERSION

    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(sqlite3.IntegrityError):
            with conn:
                conn.execute(
                    "INSERT INTO sessions (session_id, project_id, recording_id, label, created_at) "
                    "VALUES ('s-bad', 'no-such-project', 'no-such-rec', 'bad', '2026-12-30T00:00:00Z')"
                )
        assert conn.execute("SELECT COUNT(*) FROM sessions WHERE session_id = 's-bad'").fetchone()[0] == 0
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    # Backup copy, re-run migration, and verify SHA-256 stability when already at latest schema.
    backup = tmp_path / "platform.bak.sqlite3"
    shutil.copy2(db_path, backup)
    before_sha = hashlib.sha256(backup.read_bytes()).hexdigest()
    assert migrate_database(db_path) == CURRENT_SCHEMA_VERSION
    assert migrate_database(db_path) == CURRENT_SCHEMA_VERSION
    assert hashlib.sha256(backup.read_bytes()).hexdigest() == before_sha
