"""Additive SQLite schema migration 030 for offline SpikeNet2 IED screening & review."""

from __future__ import annotations

import sqlite3


def migration_032_spikenet2_source(connection: sqlite3.Connection) -> None:
    connection.execute("ALTER TABLE spikenet2_runs ADD COLUMN source_sha256 TEXT")
    connection.execute("ALTER TABLE spikenet2_runs ADD COLUMN original_sfreq_hz REAL CHECK(original_sfreq_hz > 0)")


def migration_030_spikenet2_ied_review(connection: sqlite3.Connection) -> None:
    """Create isolated SpikeNet2 run, candidate-version, event, and review-revision tables."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS spikenet2_runs (
            run_id TEXT PRIMARY KEY,
            recording_id TEXT NOT NULL,
            status TEXT NOT NULL,
            progress REAL NOT NULL DEFAULT 0.0,
            requested_start_s REAL,
            requested_end_s REAL,
            actual_start_s REAL,
            actual_end_s REAL,
            actual_start_sample INTEGER,
            actual_end_sample INTEGER,
            valid_window_count INTEGER NOT NULL DEFAULT 0,
            invalid_window_count INTEGER NOT NULL DEFAULT 0,
            valid_coverage_s REAL NOT NULL DEFAULT 0.0,
            excluded_reasons_json TEXT NOT NULL DEFAULT '{}',
            inference_key TEXT,
            contract_version TEXT NOT NULL,
            model_version TEXT,
            onnx_sha256 TEXT,
            quality_mask_version TEXT NOT NULL,
            error_code TEXT,
            error_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_spikenet2_runs_recording_created ON spikenet2_runs(recording_id, created_at DESC)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_spikenet2_runs_lookup ON spikenet2_runs(recording_id, inference_key, status)"
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS spikenet2_candidate_versions (
            version_id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            recording_id TEXT NOT NULL,
            rules_version TEXT NOT NULL,
            generation_threshold REAL NOT NULL,
            merge_gap_s REAL NOT NULL,
            max_suppressed_channels INTEGER NOT NULL,
            candidate_count INTEGER NOT NULL,
            valid_coverage_s REAL NOT NULL,
            valid_coverage_min REAL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_spikenet2_versions_run ON spikenet2_candidate_versions(run_id, created_at DESC)"
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS spikenet2_candidates (
            event_id TEXT PRIMARY KEY,
            version_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            recording_id TEXT NOT NULL,
            span_start_s REAL NOT NULL,
            span_end_s REAL NOT NULL,
            representative_time_s REAL NOT NULL,
            representative_window_index INTEGER NOT NULL,
            peak_score REAL NOT NULL,
            window_count INTEGER NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'pending',
            review_revision INTEGER NOT NULL DEFAULT 0,
            note TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_spikenet2_candidates_page "
        "ON spikenet2_candidates(version_id, span_start_s, event_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_spikenet2_candidates_recording "
        "ON spikenet2_candidates(recording_id, run_id)"
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS spikenet2_review_revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            recording_id TEXT NOT NULL,
            revision INTEGER NOT NULL,
            status TEXT NOT NULL,
            note TEXT,
            updated_at TEXT NOT NULL,
            UNIQUE(event_id, revision)
        )
        """
    )
