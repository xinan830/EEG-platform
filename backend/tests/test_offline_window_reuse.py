"""Cross-mode reuse must preserve scientific output and reject invalid evidence."""

import hashlib
import io
import json
import sqlite3

import numpy as np
import pytest

from app.models.run import RunCreateRequest
from on_demand_fixtures import configure_api, psd_config
from test_on_demand_psd_api import wait_window


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("endpoint", ["/api/runs", "/api/runs/ensure"])
def test_full_api_rejects_on_demand_even_with_synchronous_service(tmp_path, legacy, endpoint):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    if legacy:
        client.app.state.run_service = runs.base
    try:
        response = client.post(endpoint, json={
            "recording_id": recording.id, "analysis_type": "official_algorithm",
            "config": psd_config(recording), "execution_mode": "on_demand",
        })
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "RUN_REQUEST_INVALID"
        assert not runs.list(recording.id)
    finally:
        windows.close()
        client.close()


@pytest.mark.parametrize("damage,reason", [
    ("missing_manifest", "manifest_unverified"),
    ("frequency_grid", "window_output_mismatch"),
    ("cache_key", "cache_key_mismatch"),
])
def test_unverified_or_scientifically_different_window_is_recomputed(tmp_path, damage, reason):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    request = RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config=config)
    try:
        # Calculate the baseline before any on-demand artifact exists. This
        # comparison cannot pass merely by reading back a reused window.
        resolved = runs.base._resolve_request(request, recording)
        _, expected, _ = runs.base.executor.execute(request.analysis_type, recording, resolved)
        ensured = client.post("/api/analysis-windows/ensure", json={
            "recording_id": recording.id, "algorithm_id": "psd", "config": config,
            "cursor_sample": 1000,
        })
        assert ensured.status_code in {200, 202}, ensured.text
        ready = wait_window(client, ensured.json()["window_id"])
        assert ready["state"] == "ready"
        row = windows.repository.get_window(ready["window_id"])
        metadata_path = windows.artifacts_dir / f"{row.result_artifact_id}.json"
        payload_path = metadata_path.with_suffix(".npz")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if damage == "frequency_grid":
            with np.load(payload_path, allow_pickle=False) as artifact:
                arrays = {key: artifact[key] for key in artifact.files}
            arrays["axis_frequency_hz"] = arrays["axis_frequency_hz"] + 0.01
            buffer = io.BytesIO()
            np.savez_compressed(buffer, **arrays)
            payload_path.write_bytes(buffer.getvalue())
            metadata["sha256"] = hashlib.sha256(payload_path.read_bytes()).hexdigest()
        elif damage == "cache_key":
            metadata["provenance"]["scientific_cache_key"] = "different-scientific-identity"
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        digest = None if damage == "missing_manifest" else hashlib.sha256(metadata_path.read_bytes()).hexdigest()
        with sqlite3.connect(windows.repository.database_path) as connection:
            connection.execute("UPDATE dynamic_analysis_windows SET result_manifest_sha256 = ? WHERE window_id = ?",
                               (digest, row.window_id))
        runs.enqueue(request)
        result = runs.process_next()
        assert result.status.value == "completed", result.error
        provenance = result.result_summary["execution_provenance"]
        assert provenance["reused_on_demand_window_count"] == 0
        assert provenance["cache_miss_reasons"][reason] == 1
        actual = runs.base.artifacts.read_npz(runs.list_artifacts(result.run_id)[0])
        for key in ("axis_frequency_hz", "psd", "band_share"):
            np.testing.assert_allclose(actual[key], expected[key], rtol=1e-12, atol=1e-24, equal_nan=True)
    finally:
        windows.close()
        client.close()


def test_cancel_during_reuse_stops_full_run_without_publishing_artifact(tmp_path, monkeypatch):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    try:
        ensured = client.post("/api/analysis-windows/ensure", json={
            "recording_id": recording.id, "algorithm_id": "psd", "config": config,
            "cursor_sample": 1000,
        })
        assert wait_window(client, ensured.json()["window_id"])["state"] == "ready"
        provider = runs._offline_window_reuse.provider
        reused = []

        def cancelling_provider(**arguments):
            cached_window = provider(**arguments)

            def read(start_sample, end_sample, *, check_cancelled):
                result = cached_window(start_sample, end_sample, check_cancelled=check_cancelled)
                if result is not None:
                    reused.append((start_sample, end_sample))
                    runs.cancel(arguments["run"].run_id)
                return result

            return read

        monkeypatch.setattr(runs._offline_window_reuse, "provider", cancelling_provider)
        runs.enqueue(RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config=config))
        result = runs.process_next()
        assert reused
        assert result.status.value == "cancelled"
        assert not runs.list_artifacts(result.run_id)
        assert windows.get(ensured.json()["window_id"])["state"] == "ready"
    finally:
        windows.close()
        client.close()


def test_full_dynamic_run_publishes_complete_window_index_and_coverage(tmp_path):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    try:
        created = client.post("/api/runs", json={
            "recording_id": recording.id, "analysis_type": "official_algorithm", "config": config,
        })
        assert created.status_code == 202, created.text
        run = runs.process_next()
        assert run is not None and run.status.value == "completed", run.error
        coverage = run.result_summary["execution_provenance"]["coverage"]
        assert coverage["state"] == "complete"
        assert coverage["planned_windows"] == run.progress_total
        assert coverage["terminal_windows"] == run.progress_completed

        artifact = runs.list_artifacts(run.run_id)[0]
        index_path = runs.base.artifacts._window_index_path(artifact)
        assert index_path.is_file()
        index = json.loads(index_path.read_text(encoding="utf-8"))
        indexed_windows = (sum(chunk["window_count"] for chunk in index["chunks"])
                           if index["format"].endswith("chunked") else len(index["windows"]))
        assert indexed_windows == coverage["planned_windows"]
        first = runs.base.artifacts.read_window(artifact, 0)
        assert {"psd", "band_share"} <= set(first)
    finally:
        windows.close()
        client.close()


def test_full_first_publishes_windows_for_later_on_demand_reuse(tmp_path):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    try:
        created = client.post("/api/runs", json={
            "recording_id": recording.id, "analysis_type": "official_algorithm", "config": config,
        })
        assert created.status_code == 202, created.text
        run = runs.process_next()
        assert run is not None and run.status.value == "completed", run.error

        ensured = client.post("/api/analysis-windows/ensure", json={
            "recording_id": recording.id, "algorithm_id": "psd", "config": config,
            "cursor_sample": 1000,
        })
        assert ensured.status_code == 200, ensured.text
        assert ensured.json()["state"] == "ready"
        assert ensured.json()["result"]["provenance"]["served_from"] == "full_computation"
    finally:
        windows.close()
        client.close()


def test_full_window_publisher_heartbeats_long_batches(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import itertools
    import app.services.analysis.runs.offline_window_reuse as module

    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    clock = itertools.count()
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: next(clock) * 61.0))
    heartbeat_calls = 0
    original_heartbeat = module.heartbeat_full_windows_batch

    def counted_heartbeat(*args, **kwargs):
        nonlocal heartbeat_calls
        heartbeat_calls += 1
        return original_heartbeat(*args, **kwargs)

    monkeypatch.setattr(module, "heartbeat_full_windows_batch", counted_heartbeat)
    try:
        created = client.post("/api/runs", json={
            "recording_id": recording.id, "analysis_type": "official_algorithm", "config": config,
        })
        assert created.status_code == 202, created.text
        run = runs.process_next()
        assert run is not None and run.status.value == "completed", run.error
        assert heartbeat_calls >= 1
    finally:
        windows.close()
        client.close()


def test_full_window_publication_removes_artifacts_when_batch_commit_loses_lease(tmp_path, monkeypatch):
    import app.services.analysis.runs.offline_window_reuse as module

    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    written = []
    store = runs._offline_window_reuse.artifacts
    original_write = store.write
    original_commit = module.commit_full_windows_batch

    def track_write(*args, **kwargs):
        artifact_id = original_write(*args, **kwargs)
        written.append(artifact_id)
        return artifact_id

    def lose_all_leases(*args, **kwargs):
        with sqlite3.connect(windows.repository.database_path) as connection:
            connection.execute("UPDATE dynamic_analysis_attempts SET state='succeeded' WHERE state='running'")
        return original_commit(*args, **kwargs)

    monkeypatch.setattr(store, "write", track_write)
    monkeypatch.setattr(module, "commit_full_windows_batch", lose_all_leases)
    try:
        created = client.post("/api/runs", json={
            "recording_id": recording.id, "analysis_type": "official_algorithm", "config": config,
        })
        assert created.status_code == 202, created.text
        run = runs.process_next()
        assert run is not None and run.status.value == "failed"
        assert written
        assert all(not (store.directory / f"{artifact_id}{suffix}").exists()
                   for artifact_id in written for suffix in (".npz", ".json"))
    finally:
        windows.close()
        client.close()


def test_full_dynamic_run_cannot_complete_with_missing_window(tmp_path, monkeypatch):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    original_execute = runs.base.executor.execute

    def incomplete_execute(analysis_type, source_recording, resolved):
        result, arrays, unit = original_execute(analysis_type, source_recording, resolved)
        structured = result["structured"]
        structured["windows"] = structured["windows"][:-1]
        return result, arrays, unit

    monkeypatch.setattr(runs.base.executor, "execute", incomplete_execute)
    try:
        created = client.post("/api/runs", json={
            "recording_id": recording.id, "analysis_type": "official_algorithm", "config": config,
        })
        assert created.status_code == 202, created.text
        run = runs.process_next()
        assert run is not None and run.status.value == "failed"
        assert run.error is not None
        assert run.error.code == "FULL_COVERAGE_INCOMPLETE"
        assert not runs.list_artifacts(run.run_id)
    finally:
        windows.close()
        client.close()


def test_full_window_publication_failure_releases_producer_lease(tmp_path, monkeypatch):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    try:
        created = client.post("/api/runs", json={
            "recording_id": recording.id, "analysis_type": "official_algorithm", "config": config,
        })
        assert created.status_code == 202, created.text

        def fail_write(*_args, **_kwargs):
            raise OSError("simulated dynamic artifact write failure")

        monkeypatch.setattr(runs._offline_window_reuse.artifacts, "write", fail_write)
        failed = runs.process_next()
        assert failed is not None and failed.status.value == "failed"

        with sqlite3.connect(windows.repository.database_path) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM dynamic_analysis_attempts WHERE state IN ('queued', 'running')"
            ).fetchone()[0] == 0
            assert connection.execute(
                "SELECT COUNT(*) FROM dynamic_analysis_windows WHERE state = 'failed'"
            ).fetchone()[0] >= 1
    finally:
        windows.close()
        client.close()


def test_full_window_publication_failure_does_not_overwrite_a_reclaimed_window(tmp_path, monkeypatch):
    client, recording, windows, runs, _ = configure_api(tmp_path)
    config = psd_config(recording)
    reclaimed_window_ids = []
    try:
        created = client.post("/api/runs", json={
            "recording_id": recording.id, "analysis_type": "official_algorithm", "config": config,
        })
        assert created.status_code == 202, created.text

        def lose_lease_then_fail(*_args, **_kwargs):
            with sqlite3.connect(windows.repository.database_path) as connection:
                row = connection.execute(
                    "SELECT window_id, attempt_id FROM dynamic_analysis_attempts "
                    "JOIN dynamic_analysis_windows USING(window_id) WHERE dynamic_analysis_attempts.state='running' LIMIT 1"
                ).fetchone()
                assert row is not None
                reclaimed_window_ids.append(row[0])
                connection.execute(
                    "UPDATE dynamic_analysis_attempts SET state='succeeded' WHERE attempt_id=?", (row[1],)
                )
                connection.execute(
                    "UPDATE dynamic_analysis_windows SET state='ready' WHERE window_id=?", (row[0],)
                )
            raise OSError("simulated publication failure after lease loss")

        monkeypatch.setattr(runs._offline_window_reuse.artifacts, "write", lose_lease_then_fail)
        failed = runs.process_next()
        assert failed is not None and failed.status.value == "failed"
        with sqlite3.connect(windows.repository.database_path) as connection:
            assert connection.execute(
                "SELECT state FROM dynamic_analysis_windows WHERE window_id=?", (reclaimed_window_ids[0],)
            ).fetchone()[0] == "ready"
    finally:
        windows.close()
        client.close()
