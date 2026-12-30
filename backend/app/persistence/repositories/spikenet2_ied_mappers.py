"""SQLite row mappers and error wrapping helpers for SpikeNet2 IED persistence."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any

from app.persistence.database import PersistenceError, PersistenceIntegrityError


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def wrap_sqlite_error(exc: sqlite3.Error) -> PersistenceError:
    code = int(getattr(exc, "sqlite_errorcode", 0) or 0)
    if isinstance(exc, sqlite3.IntegrityError):
        return PersistenceIntegrityError(str(exc), sqlite_errorcode=code)
    return PersistenceError(str(exc), sqlite_errorcode=code)


def row_to_run(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "recording_id": row["recording_id"],
        "status": row["status"],
        "progress": float(row["progress"]),
        "requested_start_s": row["requested_start_s"],
        "requested_end_s": row["requested_end_s"],
        "actual_start_s": row["actual_start_s"],
        "actual_end_s": row["actual_end_s"],
        "actual_start_sample": row["actual_start_sample"],
        "actual_end_sample": row["actual_end_sample"],
        "valid_window_count": int(row["valid_window_count"]),
        "invalid_window_count": int(row["invalid_window_count"]),
        "valid_coverage_s": float(row["valid_coverage_s"]),
        "excluded_reasons": json.loads(row["excluded_reasons_json"] or "{}"),
        "inference_key": row["inference_key"],
        "source_sha256": row["source_sha256"],
        "original_sfreq_hz": row["original_sfreq_hz"],
        "contract_version": row["contract_version"],
        "model_version": row["model_version"],
        "onnx_sha256": row["onnx_sha256"],
        "quality_mask_version": row["quality_mask_version"],
        "error_code": row["error_code"],
        "error_message": row["error_message"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def row_to_version(row: sqlite3.Row, confirmed_count: int = 0, excluded_count: int = 0) -> dict[str, Any]:
    valid_min = row["valid_coverage_min"]
    cand_count = int(row["candidate_count"])
    cand_density = (cand_count / valid_min) if (valid_min is not None and valid_min > 0) else None
    conf_density = (confirmed_count / valid_min) if (valid_min is not None and valid_min > 0) else None
    return {
        "version_id": row["version_id"],
        "run_id": row["run_id"],
        "rules_version": row["rules_version"],
        "generation_threshold": float(row["generation_threshold"]),
        "merge_gap_s": float(row["merge_gap_s"]),
        "max_suppressed_channels": int(row["max_suppressed_channels"]),
        "candidate_count": cand_count,
        "confirmed_count": confirmed_count,
        "excluded_count": excluded_count,
        "valid_coverage_s": float(row["valid_coverage_s"]),
        "valid_coverage_min": float(valid_min) if valid_min is not None else None,
        "candidate_density_per_min": cand_density,
        "confirmed_density_per_min": conf_density,
        "created_at": row["created_at"],
    }


def row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "event_id": row["event_id"],
        "version_id": row["version_id"],
        "run_id": row["run_id"],
        "span_start_s": float(row["span_start_s"]),
        "span_end_s": float(row["span_end_s"]),
        "representative_time_s": float(row["representative_time_s"]),
        "representative_window_index": int(row["representative_window_index"]),
        "peak_score": float(row["peak_score"]),
        "window_count": int(row["window_count"]),
        "review_status": row["review_status"],
        "review_revision": int(row["review_revision"]),
        "note": row["note"],
    }
