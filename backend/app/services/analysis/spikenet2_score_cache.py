"""Rebuildable atomic disk cache for per-run SpikeNet2 raw window scores.

Strictly separated from SQLite candidate snapshots and human reviews: clearing this
cache never deletes candidate versions, events, or review revisions.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
from threading import Lock
from typing import Sequence
from uuid import uuid4

import numpy as np

from app.scientific.primitives import SpikeNet2ScoredWindow


class SpikeNet2ScoreCache:
    """Stores per-run raw window scores & masks atomically under ``cache/spikenet2_scores``."""

    def __init__(self, storage_dir: Path) -> None:
        self._root = Path(storage_dir) / "cache" / "spikenet2_scores"
        self._lock = Lock()

    def _safe_run_path(self, recording_id: str, run_id: str) -> Path:
        rec_dir = (self._root / recording_id).resolve()
        root_resolved = self._root.resolve()
        if rec_dir.parent != root_resolved:
            raise ValueError(f"Unsafe recording_id for score cache: {recording_id!r}")
        target = (rec_dir / f"{run_id}.npz").resolve()
        if target.parent != rec_dir or not target.name.endswith(".npz"):
            raise ValueError(f"Unsafe run_id for score cache: {run_id!r}")
        return target

    def write_atomic(self, recording_id: str, run_id: str, windows: Sequence[SpikeNet2ScoredWindow]) -> Path:
        target = self._safe_run_path(recording_id, run_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.parent / f"{run_id}.{uuid4().hex[:8]}.tmp.npz"
        n = len(windows)
        indices = np.array([w.window_index for w in windows], dtype=np.int64)
        start_s = np.array([w.start_s for w in windows], dtype=np.float64)
        end_s = np.array([w.end_s for w in windows], dtype=np.float64)
        raw_start = np.array([w.raw_start_sample for w in windows], dtype=np.int64)
        raw_end = np.array([w.raw_end_sample for w in windows], dtype=np.int64)
        scores = np.array([np.nan if w.score is None else float(w.score) for w in windows], dtype=np.float64)
        is_valid = np.array([w.is_valid for w in windows], dtype=bool)
        suppressed = np.array([w.suppressed_channel_count for w in windows], dtype=np.int32)
        suppressed_low = np.array([w.suppressed_low_mask for w in windows], dtype=np.uint64)
        suppressed_high = np.array([w.suppressed_high_mask for w in windows], dtype=np.uint64)
        reasons = np.array([w.invalid_reason or "" for w in windows], dtype=str) if n else np.empty((0,), dtype=str)

        try:
            with tmp_path.open("wb") as fh:
                np.savez_compressed(
                    fh,
                    window_index=indices,
                    start_s=start_s,
                    end_s=end_s,
                    raw_start_sample=raw_start,
                    raw_end_sample=raw_end,
                    score=scores,
                    is_valid=is_valid,
                    suppressed_channel_count=suppressed,
                    suppressed_low_mask=suppressed_low,
                    suppressed_high_mask=suppressed_high,
                    invalid_reason=reasons,
                )
                fh.flush()
                os.fsync(fh.fileno())
            with self._lock:
                os.replace(tmp_path, target)
            return target
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    def has_cache(self, recording_id: str, run_id: str) -> bool:
        try:
            return self._safe_run_path(recording_id, run_id).is_file()
        except ValueError:
            return False

    def read_scores(self, recording_id: str, run_id: str, *, offset: int = 0, limit: int | None = None) -> list[SpikeNet2ScoredWindow] | None:
        target = self._safe_run_path(recording_id, run_id)
        if not target.is_file():
            return None
        with self._lock:
            with np.load(target, allow_pickle=False) as data:
                indices = data["window_index"]
                start_s = data["start_s"]
                end_s = data["end_s"]
                raw_start = data["raw_start_sample"]
                raw_end = data["raw_end_sample"]
                scores = data["score"]
                is_valid = data["is_valid"]
                suppressed = data["suppressed_channel_count"]
                suppressed_low = data["suppressed_low_mask"] if "suppressed_low_mask" in data.files else None
                suppressed_high = data["suppressed_high_mask"] if "suppressed_high_mask" in data.files else None
                try:
                    reasons = data["invalid_reason"]
                except ValueError:
                    return None  # Legacy object arrays must never be unpickled.
                result: list[SpikeNet2ScoredWindow] = []
                stop = len(indices) if limit is None else min(len(indices), offset + limit)
                for i in range(offset, stop):
                    sc = float(scores[i])
                    reason = str(reasons[i]) if reasons[i] else None
                    result.append(SpikeNet2ScoredWindow(
                        window_index=int(indices[i]),
                        start_s=float(start_s[i]),
                        end_s=float(end_s[i]),
                        raw_start_sample=int(raw_start[i]),
                        raw_end_sample=int(raw_end[i]),
                        score=None if not np.isfinite(sc) else sc,
                        is_valid=bool(is_valid[i]),
                        invalid_reason=reason,
                        suppressed_channel_count=int(suppressed[i]),
                        suppressed_low_mask=0 if suppressed_low is None else int(suppressed_low[i]),
                        suppressed_high_mask=0 if suppressed_high is None else int(suppressed_high[i]),
                    ))
                return result

    def delete_run_cache(self, recording_id: str, run_id: str) -> None:
        with self._lock:
            try:
                self._safe_run_path(recording_id, run_id).unlink(missing_ok=True)
            except ValueError:
                return

    def delete_recording(self, recording_id: str) -> None:
        rec_dir = (self._root / recording_id).resolve()
        if rec_dir.parent != self._root.resolve():
            return
        with self._lock:
            if rec_dir.is_dir():
                shutil.rmtree(rec_dir, ignore_errors=True)

    def cleanup_stale_temp_files(self) -> int:
        if not self._root.is_dir():
            return 0
        removed = 0
        with self._lock:
            for tmp in self._root.rglob("*.tmp.npz"):
                try:
                    tmp.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    continue
        return removed

    def inspect_cache(self) -> tuple[int, int]:
        if not self._root.is_dir():
            return (0, 0)
        count = 0
        total_bytes = 0
        with self._lock:
            for path in self._root.rglob("*.npz"):
                if path.is_file():
                    count += 1
                    total_bytes += path.stat().st_size
        return (count, total_bytes)

    def clear_all(self) -> tuple[int, int]:
        count, total_bytes = self.inspect_cache()
        with self._lock:
            if self._root.is_dir():
                shutil.rmtree(self._root, ignore_errors=True)
        return (count, total_bytes)
