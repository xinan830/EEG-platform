from __future__ import annotations

import json
import struct
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest

from app.algorithm_runtime.contracts import OFFICIAL_ALGORITHM_RESULT_CONTRACT_VERSION
from app.bootstrap import build_builtin_registry
from app.models.run import AnalysisRun, RunCreateRequest, RunStatus
from app.persistence.clock import utc_now
from app.persistence.repositories.run import RunRepository, _json
from app.services.analysis.official_algorithm_catalog import ensure_official_definitions
from app.services.analysis.runs.artifacts import ArtifactStore, WindowIndexUnavailable
from app.services.analysis.runs.run_queue import PersistentRunQueue
from app.services.analysis.runs.completed_run_window_fallback import try_materialize_from_completed_run
from app.services.analysis.window_evidence import decode_window_evidence, encode_window_evidence
from app.services.analysis.runs.offline_window_reuse import OfflineWindowReuse
from app.services.analysis.windows.on_demand_dynamic import DynamicWindowService
from app.algorithm_runtime.on_demand import DynamicWindowRequest
from app.services.recordings.recordings import RecordingService
from tests.test_wpf_recording import _write_fixture


def _create_wpf_recording(tmp_path, *, duration_s: int = 610):
    root = tmp_path / "storage"
    rec_svc = RecordingService(root / "recordings", root / "platform.sqlite3")
    raw_dir = rec_svc.storage_dir / "wpf_src"
    _write_fixture(raw_dir)
    # Rewrite fixture as 200 Hz x duration_s clean sine wave for 1 channel ("F3")
    sfreq = 200.0
    n_samples = int(duration_s * sfreq)
    t = np.arange(n_samples, dtype=np.float64) / sfreq
    signal_v = 12e-6 * np.sin(2.0 * np.pi * 10.0 * t)
    samples = np.column_stack([signal_v, np.arange(n_samples, dtype=np.float64)])
    bin_path = raw_dir / "samples-000001.bin"
    with bin_path.open("wb") as stream:
        stream.write(struct.pack("<qiiq", 0, n_samples, 2, 0))
        samples.astype("<f8").tofile(stream)
    manifest_path = raw_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["SamplingRateHz"] = sfreq
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    summary_path = raw_dir / "recording-summary.json"
    summary_path.write_text(json.dumps({"status": "completed", "effective_sample_count": n_samples, "sampling_rate_hz": sfreq}), encoding="utf-8")
    imported = rec_svc.register_wpf_recording(str(raw_dir))
    return rec_svc, imported, root


def test_large_completed_psd_run_serves_on_demand_window_from_chunk_and_falls_back_on_corruption(tmp_path):
    rec_svc, rec, root = _create_wpf_recording(tmp_path, duration_s=605)
    registry = build_builtin_registry()
    queue = PersistentRunQueue(rec_svc, rec_svc.database_path, root / "artifacts", algorithm_registry=registry)
    ensure_official_definitions(queue.base.definition_service)
    cfg = {
        "algorithm_id": "psd", "channels": [rec.channels[0]], "mode": "dynamic",
        "time": {"start_s": 0.0, "end_s": 605.0},
        "dynamic_window_s": 10.0, "refresh_step_s": 1.0,
        "low_hz": 1.0, "high_hz": 50.0, "notch_hz": 50.0,
    }
    run = queue.enqueue(RunCreateRequest(recording_id=rec.id, analysis_type="official_algorithm", config=cfg))
    completed = queue.process_next("batch")
    assert completed is not None and completed.status == RunStatus.COMPLETED
    windows = completed.result_summary["structured"]["windows"]
    assert len(windows) > ArtifactStore.MAX_WINDOWS_PER_CHUNK

    artifact = queue.base.artifacts.repository.list_artifacts(completed.run_id)[0]
    win_550 = windows[550]
    row_550 = queue.base.artifacts.read_window(artifact, 550)
    expected_ev = decode_window_evidence(row_550["window_evidence_json"])[0]

    service = DynamicWindowService(
        rec_svc, registry, rec_svc.database_path, root / "artifacts",
        completed_run_fallback=try_materialize_from_completed_run,
    )
    try:
        psd_cls = type(registry.get("psd"))
        with patch.object(psd_cls, "execute_window", side_effect=AssertionError("should not compute")):
            resp = service.ensure(DynamicWindowRequest(
                recording_id=rec.id, algorithm_id="psd", config=cfg,
                cursor_sample=win_550["end_sample"], request_id="req-chunk-550",
            ))
        assert resp["state"] == "ready"
        assert resp["result"]["provenance"]["served_from"] == "completed_full_run_chunk"
        np.testing.assert_allclose(resp["result"]["arrays"]["psd"], row_550["psd"], rtol=1e-12, atol=1e-24)
        assert resp["result"]["evidence"] == expected_ev

        # Corrupt chunk digest -> must fall back cleanly to normal on-demand computation
        index_path = queue.base.artifacts._window_index_path(artifact)
        index_data = json.loads(index_path.read_text(encoding="utf-8"))
        chunk_path = queue.base.artifacts.root / index_data["chunks"][1]["path"]
        chunk_path.write_bytes(b"corrupted")
        win_555 = windows[555]
        resp2 = service.ensure(DynamicWindowRequest(
            recording_id=rec.id, algorithm_id="psd", config=cfg,
            cursor_sample=win_555["end_sample"], request_id="req-fallback-555",
        ))
        if resp2["state"] != "ready":
            for _ in range(100):
                import time
                time.sleep(0.02)
                polled = service.get(resp2["window_id"])
                if polled["state"] == "ready":
                    resp2 = polled
                    break
        assert resp2["state"] == "ready"
    finally:
        service.close(wait=True)


def test_run_repository_json_rejects_nonfinite_and_update_status_matches_get(tmp_path):
    with pytest.raises(ValueError):
        _json({"bad": float("nan")})
    with pytest.raises(ValueError):
        _json({"bad": float("inf")})

    repo = RunRepository(tmp_path / "runs.sqlite3")
    now = utc_now()
    run = repo.create(AnalysisRun(
        run_id="run-1", recording_id="rec", analysis_type="official_algorithm",
        status=RunStatus.QUEUED, definition_id="d", definition_version="1",
        scientific_version="1", implementation_version="1", config={"x": "中文"}, config_sha256="0" * 64,
        cache_key="k", requested_range={}, channel_mapping={}, reference={},
        filters={}, window={}, quality_rules={}, environment={}, created_at=now, updated_at=now,
    ))
    repo.update_status(run.run_id, RunStatus.RUNNING)
    updated = repo.update_status(
        run.run_id, RunStatus.COMPLETED,
        actual_range={"start_s": 0.0, "end_s": 10.0},
        result_summary={"ok": True, "label": "完成"},
        reused_from_run_id="run-0",
    )
    assert updated == repo.get(run.run_id)


def test_parallel_write_npz_commits_and_rolls_back_on_chunk_failure(tmp_path):
    repo = RunRepository(tmp_path / "runs.sqlite3")
    now = utc_now()
    repo.create(AnalysisRun(
        run_id="run-par", recording_id="rec", analysis_type="official_algorithm",
        status=RunStatus.COMPLETED, definition_id="d", definition_version="1",
        scientific_version="1", implementation_version="1", config={}, config_sha256="0" * 64,
        cache_key="k", requested_range={}, channel_mapping={}, reference={},
        filters={}, window={}, quality_rules={}, environment={}, created_at=now, updated_at=now,
    ))
    store = ArtifactStore(repo, tmp_path / "artifacts")
    windows = [SimpleNamespace(evidence={"idx": i}) for i in range(600)]
    ranges = [{"start_sample": i * 200, "end_sample": (i + 5) * 200} for i in range(600)]
    arrays = {
        "axis_time_s": np.arange(600, dtype=float),
        "psd": np.ones((600, 2), dtype=float),
        "window_evidence_json": encode_window_evidence(windows),
    }
    artifact = store.write_npz("run-par", "official_algorithm", arrays, window_ranges=ranges)
    assert np.allclose(store.read_window(artifact, 550)["psd"], 1.0)

    # Trigger chunk size failure -> verify clean rollback
    with patch.object(ArtifactStore, "MAX_WINDOW_CHUNK_BYTES", 16):
        with pytest.raises(WindowIndexUnavailable):
            store.write_npz("run-par", "official_algorithm", arrays, window_ranges=ranges)
    assert len(repo.list_artifacts("run-par")) == 1


def test_offline_window_reuse_throttles_cold_sqlite_queries(tmp_path):
    rec_svc, rec, root = _create_wpf_recording(tmp_path, duration_s=20)
    registry = build_builtin_registry()
    reuse = OfflineWindowReuse(rec_svc.database_path, root / "artifacts")
    resolved = {
        "config": {
            "algorithm_id": "psd", "channels": [rec.channels[0]], "mode": "dynamic",
            "time": {"start_s": 0.0, "end_s": 20.0}, "dynamic_window_s": 10.0, "refresh_step_s": 1.0,
        },
        "definition_id": "psd", "definition_version": "1", "definition_sha256": "a" * 64,
        "scientific_version": registry.get("psd").manifest.scientific_version,
        "scientific_context": {"sampling_rate_hz": 200.0, "replay_context": {}},
    }
    run = SimpleNamespace(
        run_id="r-reuse", recording_id=rec.id, project_id=None,
        analysis_type="official_algorithm", implementation_version="1", cache_key="k",
    )
    calls = 0
    orig = reuse.repository.latest_windows

    def counted(*a, **kw):
        nonlocal calls
        calls += 1
        return orig(*a, **kw)

    reuse.repository.latest_windows = counted
    provider = reuse.provider(run=run, resolved=resolved, registry=registry, source_sha256="sha")
    assert provider is not None
    assert calls == 1
    for i in range(50):
        assert provider(i * 200, (i + 10) * 200) is None
    assert calls == 1
