r"""Cold, isolated full-run benchmark for a long EDF/BDF RBP recording.

Usage from the repository root:
    backend\.venv\Scripts\python.exe backend/scripts/benchmark_long_recording_rbp.py <recording.edf>

The source file is read-only. Recording metadata, SQLite state, and result artifacts
are written under a temporary directory and removed when the command exits.
"""

from __future__ import annotations

import argparse
import asyncio
import ast
import gc
import json
import logging
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

from threadpoolctl import threadpool_limits

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.bootstrap import build_builtin_registry
from app.models.run import RunCreateRequest
from app.services.analysis.official_algorithm_catalog import ensure_official_definitions
from app.services.analysis.runs.run_queue import PersistentRunQueue
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.scientific.primitives.spectral import default_scientific_workers
from app.services.recordings.recording_import import EdfBdfImportService
from app.services.recordings.recordings import RecordingService


class _TimingHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.timings: dict[str, float] = {}

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        marker = "timings_ms="
        if record.name == "brain_platform.run" and marker in message:
            try:
                self.timings = ast.literal_eval(message.split(marker, 1)[1])
            except (SyntaxError, ValueError):
                self.timings = {}


async def _chunks(path: Path):
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            yield chunk


async def _never_cancel() -> None:
    return None


def run_benchmark(
    source: Path,
    channel: str | None,
    *,
    all_channels: bool = False,
    max_workers: int = 4,
) -> dict[str, Any]:
    if not source.is_file() or source.suffix.lower() not in {".edf", ".bdf"}:
        raise ValueError("input must be an existing EDF or BDF file")
    if max_workers not in {1, 2, 4}:
        raise ValueError("max_workers must be 1, 2, or 4")
    handler = _TimingHandler()
    logger = logging.getLogger("brain_platform.run")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        with tempfile.TemporaryDirectory(prefix="eeg-rbp-cold-benchmark-") as temp:
            root = Path(temp)
            recordings = RecordingService(root / "recordings", root / "platform.sqlite3")
            importer = EdfBdfImportService(recordings)
            staged = asyncio.run(importer.stage_upload(source.name, _chunks(source), _never_cancel))
            try:
                recording = importer.publish_standalone(staged)
            finally:
                staged.path.unlink(missing_ok=True)

            analyzed_channels = (
                list(recording.channels) if all_channels
                else [channel or next((name for name in recording.channels if name.casefold().startswith("c4")), recording.channels[0])]
            )
            for name in analyzed_channels:
                if name.casefold() not in {item.casefold() for item in recording.channels}:
                    raise ValueError(f"channel {name!r} is not present in the recording")
            selected = analyzed_channels[0]

            queue = PersistentRunQueue(
                recordings,
                recordings.database_path,
                root / "artifacts",
                compute_coordinator=ScientificComputeCoordinator(
                    max_active=min(max_workers, default_scientific_workers())
                ),
                algorithm_registry=build_builtin_registry(),
            )
            ensure_official_definitions(queue.base.definition_service)
            request = RunCreateRequest(
                recording_id=recording.id,
                analysis_type="official_algorithm",
                config={
                    "algorithm_id": "rbp",
                    "mode": "dynamic",
                    "channel": selected,
                    "channels": analyzed_channels,
                    "time": {"start_s": 0.0, "end_s": float(recording.duration_s)},
                    "dynamic_window_s": 10.0,
                    "refresh_step_s": 1.0,
                    "notch_hz": 50.0,
                },
            )
            run = queue.enqueue(request)
            wall_start, cpu_start = time.perf_counter(), time.process_time()
            with threadpool_limits(limits=1):
                completed = queue.process_next("batch")
            elapsed_s = time.perf_counter() - wall_start
            cpu_s = time.process_time() - cpu_start
            if completed is None or completed.status.value != "completed":
                raise RuntimeError(f"RBP benchmark run ended with {getattr(completed, 'status', None)}")
            windows = int(completed.progress_total or run.progress_total or 0)
            artifact_bytes = sum(path.stat().st_size for path in (root / "artifacts").rglob("*") if path.is_file())
            cpu_count = max(1, os.cpu_count() or 1)
            report = {
                "source": str(source.resolve()),
                "source_bytes": source.stat().st_size,
                "recording": {
                    "sampling_rate_hz": recording.sfreq,
                    "duration_s": recording.duration_s,
                    "channel_count": len(recording.channels),
                    "channels": list(recording.channels),
                    "analyzed_channels": analyzed_channels,
                },
                "configuration": {"algorithm": "rbp", "window_s": 10, "step_s": 1, "notch_hz": 50},
                "compute_max_workers": min(max_workers, default_scientific_workers()),
                "run_id": completed.run_id,
                "status": completed.status.value,
                "window_count": windows,
                "wall_elapsed_s": round(elapsed_s, 3),
                "process_cpu_s": round(cpu_s, 3),
                "artifact_bytes": artifact_bytes,
                "artifact_total_mb": round(artifact_bytes / (1024 * 1024), 2),
                "cpu_cores_used_average": round(cpu_s / elapsed_s, 3) if elapsed_s else 0,
                "machine_cpu_percent_average": round(100 * cpu_s / elapsed_s / cpu_count, 2) if elapsed_s else 0,
                "stage_timings_ms": handler.timings,
                "cache_state": "application cache cold; temporary DB/artifacts (OS page cache not cleared)",
            }
            del queue, recordings, importer, recording, staged, completed, run, request
            gc.collect()
            return report
    finally:
        logger.removeHandler(handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path, help="source EDF/BDF (never modified)")
    parser.add_argument("--channel", help="EEG channel; defaults to first C4 channel, then first channel")
    parser.add_argument("--all-channels", action="store_true", help="Benchmark all recording channels")
    parser.add_argument("--workers", type=int, choices=(1, 2, 4), default=4,
                        help="bounded batch concurrency (default: 4)")
    args = parser.parse_args()
    try:
        print(json.dumps(
            run_benchmark(
                args.recording, args.channel, all_channels=args.all_channels, max_workers=args.workers,
            ),
            ensure_ascii=False,
            indent=2,
        ))
    except Exception as exc:
        parser.exit(1, f"benchmark failed: {type(exc).__name__}: {exc}\n{traceback.format_exc()}")


if __name__ == "__main__":
    main()
