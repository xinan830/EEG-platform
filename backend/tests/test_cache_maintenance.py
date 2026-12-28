"""Settings maintenance must remove cache identities without touching science history."""

import asyncio
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.api.cache_maintenance import router
from app.api.live_filters import router as live_filters_router
from app.api.live_recordings import router as live_recordings_router
from app.core.cache_maintenance_gate import CacheMaintenanceGate, CacheMaintenanceMiddleware
from app.services.analysis.windows.cache_maintenance import CacheMaintenanceService
from app.models.run import RunCreateRequest
from app.persistence.repositories.run import RunRepository
from app.persistence.migrations import migrate_database
from app.services.viewer.live_filter import LiveFilterService
from app.services.live_analysis.live_recording_access import LiveRecordingAccessService
from app.services.live_analysis.live_analysis_contracts import LiveAnalysisAlgorithmRegistry
from app.services.live_analysis.live_analysis_coordinator import LiveAnalysisCoordinator
from on_demand_fixtures import configure_api, psd_config, source_hashes
from test_on_demand_psd_api import wait_window


ENDPOINT = "/api/maintenance/cache/clear"
DYNAMIC = {"dynamic_analysis_sessions", "dynamic_analysis_windows",
           "dynamic_analysis_attempts", "dynamic_analysis_subscriptions"}


@pytest.fixture
def setup(tmp_path):
    client, recording, windows, runs, source = configure_api(tmp_path)
    gate = CacheMaintenanceGate()
    windows._planner.spectral_analysis = runs.spectral_analysis
    service = CacheMaintenanceService(windows, runs._offline_window_reuse.artifacts,
                                      runs.offline_scientific_preprocessing.clear_caches)
    client.app.state.cache_maintenance_service = service
    client.app.add_middleware(CacheMaintenanceMiddleware, gate=gate)
    client.app.include_router(router)
    try:
        yield client, recording, windows, runs, source, service, gate
    finally:
        windows.close(wait=True)
        client.close()


def ready_window(client, recording):
    result = client.post("/api/analysis-windows/ensure", json={
        "recording_id": recording.id, "algorithm_id": "psd", "cursor_sample": 1000,
        "config": psd_config(recording),
    })
    assert result.status_code in {200, 202}, result.text
    return wait_window(client, result.json()["window_id"])


def protected_rows(database):
    with sqlite3.connect(database) as connection:
        names = [r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: connection.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall()
                for t in names if t not in DYNAMIC | {"audit_events", "analysis_run_cache_invalidations"}}


def test_clear_invalidates_full_run_reuse_without_deleting_history(setup, monkeypatch):
    client, recording, windows, runs, source, _, _ = setup
    request = RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm",
                               config=psd_config(recording))
    old = runs.enqueue(request)
    assert runs.process_next().status.value == "completed"
    assert runs.enqueue(request, reuse_completed=True).run_id == old.run_id
    before, hashes = protected_rows(windows.repository.database_path), source_hashes(source)
    artifacts = {p: p.read_bytes() for p in runs.base.artifacts.root.rglob("*")
                 if p.is_file() and windows.artifacts_dir not in p.parents}
    response = client.post(ENDPOINT, json={})
    assert response.status_code == 200, response.text
    assert response.json()["invalidated_runs"] == 1
    assert protected_rows(windows.repository.database_path) == before
    assert source_hashes(source) == hashes
    assert all(path.read_bytes() == content for path, content in artifacts.items())
    assert client.get(f"/api/runs/{old.run_id}/artifacts").status_code == 200
    # A new repository must observe invalidation too (including after restart).
    migrate_database(windows.repository.database_path)
    assert RunRepository(windows.repository.database_path).find_completed_cache(old.cache_key) is None
    assert client.post(ENDPOINT, json={}).json()["invalidated_runs"] == 0
    ensured = client.post("/api/runs/ensure", json=request.model_dump(mode="json"))
    assert ensured.status_code == 202, ensured.text
    assert ensured.json()["run_id"] != old.run_id
    calls = []
    execute = runs.base.executor.execute
    def counted(*args, **kwargs):
        calls.append(True)
        return execute(*args, **kwargs)
    monkeypatch.setattr(runs.base.executor, "execute", counted)
    completed = runs.process_next()
    assert completed.status.value == "completed" and calls == [True]
    assert completed.reused_from_run_id is None
    assert completed.result_summary["execution_provenance"]["served_from"] == "full_computation"
    assert runs.enqueue(request, reuse_completed=True).run_id == completed.run_id


def test_clear_resets_prepared_sources_but_preserves_reviewed_ica(setup):
    client, recording, _, runs, _, _, _ = setup
    request = RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm",
                               config=psd_config(recording))
    old = runs.base.create(request)
    assert old.status.value == "completed"
    preprocessing = runs.offline_scientific_preprocessing
    sources = list(preprocessing.prepared_cache._entries.values())
    assert sources
    before = runs.spectral_analysis.load_spectrogram(recording, 0, 5, ["F3-REF"],
                                                   high_hz=30, notch_hz=None)
    assert preprocessing.window_cache_stats()["entries"] > 0
    model = object()
    ica = preprocessing.ica_review_cache
    ica.put("reviewed", model, recording_id=recording.id, token=ica.publication_token(recording.id))
    assert client.post(ENDPOINT, json={}).status_code == 200
    assert not preprocessing.prepared_cache._entries
    assert preprocessing.window_cache_stats()["entries"] == 0
    assert ica.get("reviewed") is model
    fresh = runs.base.create(request)
    assert fresh.status.value == "completed" and fresh.reused_from_run_id is None
    assert preprocessing.prepared_cache._entries
    assert all(new is not old_source for new in preprocessing.prepared_cache._entries.values() for old_source in sources)
    after = runs.spectral_analysis.load_spectrogram(recording, 0, 5, ["F3-REF"],
                                                  high_hz=30, notch_hz=None)
    assert after["power_linear"] == before["power_linear"]
    assert preprocessing.window_cache_stats()["entries"] > 0


@pytest.mark.parametrize("missing_files", [False, True])
def test_clear_preserves_sources_history_schema_and_can_recompute(setup, missing_files):
    client, recording, windows, runs, source, service, _ = setup
    old = ready_window(client, recording)
    before = protected_rows(windows.repository.database_path)
    hashes = source_hashes(source)
    historical = runs.base.artifacts.root / "historical-result.npz"
    historical.write_bytes(b"historical scientific artifact")
    with sqlite3.connect(windows.repository.database_path) as connection:
        schema = connection.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall()
    if missing_files:
        for path in windows.artifacts_dir.iterdir():
            path.unlink()
    response = client.post(ENDPOINT, json={}, headers={"X-Request-ID": "settings-clear"})
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["status"] == "cleared" and value["deleted_windows"] == 1
    assert value["deleted_files"] == (0 if missing_files else 2)
    assert (value["freed_bytes"] == 0) is missing_files
    assert not list(windows.artifacts_dir.iterdir())
    assert protected_rows(windows.repository.database_path) == before
    assert source_hashes(source) == hashes
    assert historical.read_bytes() == b"historical scientific artifact"
    assert not windows._artifact_store._read_cache
    assert not service.reuse_artifacts._read_cache
    assert windows._artifact_store._directory_usage[windows.artifacts_dir.resolve()] == 0
    with sqlite3.connect(windows.repository.database_path) as connection:
        assert all(connection.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] == 0 for t in DYNAMIC)
        assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
        assert connection.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall() == schema
        assert connection.execute("SELECT COUNT(*) FROM audit_events WHERE action='cache.clear' AND request_id='settings-clear'").fetchone()[0] == 1
    assert client.post(ENDPOINT, json={}).json()["deleted_windows"] == 0
    new = ready_window(client, recording)
    assert new["window_id"] != old["window_id"]
    assert new["result"]["arrays"] == old["result"]["arrays"]


def test_pending_executor_refuses_cleanup_without_mutating_files(setup):
    client, recording, windows, runs, _, _, _ = setup
    completed = runs.base.create(RunCreateRequest(recording_id=recording.id,
        analysis_type="official_algorithm", config=psd_config(recording)))
    old = ready_window(client, recording)
    windows._pending["injected-finishing-job"] = object()
    try:
        response = client.post(ENDPOINT, json={})
        assert response.status_code == 409 and response.json()["code"] == "CACHE_BUSY"
        assert windows.get(old["window_id"])["state"] == "ready"
        assert len(list(windows.artifacts_dir.iterdir())) == 2
        assert runs.repository.find_completed_cache(completed.cache_key).run_id == completed.run_id
    finally:
        windows._pending.pop("injected-finishing-job")


def test_file_failure_is_partial_and_retry_removes_orphans(setup, monkeypatch):
    client, recording, windows, runs, _, service, _ = setup
    completed = runs.base.create(RunCreateRequest(recording_id=recording.id,
        analysis_type="official_algorithm", config=psd_config(recording)))
    ready_window(client, recording)
    original = Path.unlink
    with monkeypatch.context() as patch:
        def denied(path, *args, **kwargs):
            if path.parent == windows.artifacts_dir:
                raise PermissionError("injected locked artifact")
            return original(path, *args, **kwargs)
        patch.setattr(Path, "unlink", denied)
        response = client.post(ENDPOINT, json={}, headers={"X-Request-ID": "partial-clear"})
        assert response.status_code == 500 and response.json()["code"] == "CACHE_FILES_REMAIN"
        assert response.json()["request_id"] == "partial-clear"
        assert not windows.repository.published_artifact_ids()
        assert len(list(windows.artifacts_dir.iterdir())) == 2
        assert not service.reuse_artifacts._read_cache
        assert runs.repository.find_completed_cache(completed.cache_key) is None
    assert client.post(ENDPOINT, json={}).json()["deleted_files"] == 2


def test_no_path_argument_is_accepted(setup):
    client, *_ = setup
    response = client.post(ENDPOINT, json={"path": "recordings", "sql": "DELETE FROM recordings"})
    assert response.status_code == 422


def test_queued_attempt_and_full_run_block_cleanup(setup):
    client, recording, windows, runs, _, _, _ = setup
    completed = runs.base.create(RunCreateRequest(recording_id=recording.id,
        analysis_type="official_algorithm", config=psd_config(recording)))
    old = ready_window(client, recording)
    queued = windows.repository.ensure_window(old["session_id"], start_sample=1000, end_sample=2000,
                                              start_s=5, end_s=10)
    attempt = windows.repository.create_attempt(queued.window_id, "queued-cache-test")
    response = client.post(ENDPOINT, json={})
    assert response.status_code == 409 and response.json()["code"] == "CACHE_BUSY"
    assert windows.repository.get_window(old["window_id"]).state == "ready"
    assert runs.repository.find_completed_cache(completed.cache_key).run_id == completed.run_id
    with windows.repository._connect() as connection:
        connection.execute("UPDATE dynamic_analysis_attempts SET state='cancelled' WHERE attempt_id=?", (attempt.attempt_id,))
    created = client.post("/api/runs", json={"recording_id": recording.id,
        "analysis_type": "official_algorithm", "config": psd_config(recording)})
    assert created.status_code == 202, created.text
    response = client.post(ENDPOINT, json={})
    assert response.status_code == 409 and response.json()["code"] == "CACHE_BUSY"
    assert runs.repository.find_completed_cache(completed.cache_key).run_id == completed.run_id
    assert runs.process_next().status.value == "completed"
    before = protected_rows(windows.repository.database_path)
    artifacts = {p.name: p.read_bytes() for p in runs.base.artifacts.root.glob("*.npz")}
    assert client.post(ENDPOINT, json={}).status_code == 200
    assert protected_rows(windows.repository.database_path) == before
    assert {p.name: p.read_bytes() for p in runs.base.artifacts.root.glob("*.npz")} == artifacts


def test_missing_directory_is_recreated_and_unknown_content_is_preserved(setup):
    client, _, windows, _, _, _, _ = setup
    windows.artifacts_dir.rmdir()
    assert client.post(ENDPOINT, json={}).status_code == 200
    assert windows.artifacts_dir.is_dir()
    protected = windows.artifacts_dir / "unexpected-recording.bin"
    protected.write_bytes(b"do not guess ownership")
    response = client.post(ENDPOINT, json={})
    assert response.status_code == 409 and response.json()["code"] == "CACHE_PATH_UNSAFE"
    assert protected.read_bytes() == b"do not guess ownership"


def test_linked_cache_file_is_refused(setup, tmp_path):
    client, _, windows, _, _, _, _ = setup
    source = tmp_path / "protected.json"
    source.write_text("raw metadata", encoding="utf-8")
    linked = windows.artifacts_dir / "link.json"
    try:
        linked.symlink_to(source)
    except OSError:
        pytest.skip("Windows symbolic links are unavailable without the required privilege")
    response = client.post(ENDPOINT, json={})
    assert response.status_code == 409 and response.json()["code"] == "CACHE_PATH_UNSAFE"
    assert source.read_text(encoding="utf-8") == "raw metadata"


def test_middleware_holds_gate_until_last_body_and_releases_exceptions():
    async def run():
        gate = CacheMaintenanceGate()
        entered, finish = asyncio.Event(), asyncio.Event()
        async def app(scope, receive, send):
            entered.set()
            await finish.wait()
            raise RuntimeError("response failed")
        async def receive():
            return {"type": "http.disconnect"}
        async def send(message):
            pass
        middleware = CacheMaintenanceMiddleware(app, gate)
        running = asyncio.create_task(middleware({"type": "http", "path": "/api/results", "method": "GET"}, receive, send))
        await entered.wait()
        assert not gate.try_enter(exclusive=True)
        finish.set()
        with pytest.raises(RuntimeError, match="response failed"):
            await running
        assert gate.try_enter(exclusive=True)
        gate.leave(exclusive=True)
    asyncio.run(run())


def test_gate_keeps_full_response_exclusive_and_releases_after_failure():
    gate = CacheMaintenanceGate()
    assert gate.try_enter(exclusive=False)
    assert not gate.try_enter(exclusive=True)
    gate.leave(exclusive=False)
    assert gate.try_enter(exclusive=True)
    assert not gate.try_enter(exclusive=True)
    assert not gate.try_enter(exclusive=False)
    gate.leave(exclusive=True)
    assert gate.try_enter(exclusive=False)
    gate.leave(exclusive=False)


def test_requests_are_rejected_while_clear_owns_gate(setup, monkeypatch):
    client, _, _, _, _, service, _ = setup
    entered, release = threading.Event(), threading.Event()
    original = service.clear
    def blocked():
        entered.set()
        assert release.wait(5)
        return original()
    monkeypatch.setattr(service, "clear", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(client.post, ENDPOINT, json={})
        try:
            assert entered.wait(5)
            response = client.get("/api/analysis-windows/absent", headers={"X-Request-ID": "blocked-read"})
            assert response.status_code == 409 and response.json()["code"] == "CACHE_BUSY"
            assert response.json()["request_id"] == "blocked-read"
            assert client.post(ENDPOINT, json={}).status_code == 409
        finally:
            release.set()
        assert future.result().status_code == 200
    assert client.get("/api/analysis-windows/absent").status_code == 404


def test_live_batches_continue_during_maintenance_and_keep_their_state(setup, request):
    client, _, _, _, _, _, gate = setup
    client.app.state.live_filter_service = LiveFilterService()
    client.app.state.live_recording_access_service = LiveRecordingAccessService()
    from app.services.live_analysis.faa_periods import FaaPeriodService
    client.app.state.faa_period_service = FaaPeriodService()
    request.addfinalizer(client.app.state.faa_period_service.shutdown)
    coordinator = LiveAnalysisCoordinator(LiveAnalysisAlgorithmRegistry(()))
    client.app.state.live_analysis_coordinator = coordinator
    request.addfinalizer(coordinator.shutdown)
    client.app.include_router(live_filters_router)
    client.app.include_router(live_recordings_router)
    assert client.post("/api/live-filters/sessions", json={
        "session_id": "live", "sampling_rate_hz": 200, "channel_count": 1,
        "eeg_channel_indexes": [0], "low_cut_hz": 1, "high_cut_hz": 40,
    }).status_code == 201
    assert client.post("/api/live-recordings/sessions", json={
        "session_id": "live", "stream_revision": "1", "schema_revision": "1",
        "sampling_rate_hz": 200, "channel_names": ["F3"], "channel_units": ["V"],
    }).status_code == 201
    assert gate.try_enter(exclusive=True)
    try:
        filtered = client.post("/api/live-filters/sessions/live/batches",
                               json={"sample_count": 2, "values_v": [1e-6, 2e-6]})
        assert filtered.status_code == 200 and len(filtered.json()["values_v"]) == 2
        appended = client.post("/api/live-recordings/sessions/live/batches/binary",
                               params={"first_sample_counter": 100, "sample_count": 2}, content=bytes(16))
        assert appended.status_code == 200
    finally:
        gate.leave(exclusive=True)
    assert client.post(ENDPOINT, json={}).status_code == 200
    live_range = client.get("/api/live-recordings/sessions/live/range")
    assert live_range.status_code == 200 and live_range.json()["range"]["high_watermark_sample"] == 101
    assert client.post("/api/live-filters/sessions/live/batches",
                       json={"sample_count": 1, "values_v": [3e-6]}).status_code == 200


def test_settings_clear_removes_replay_checkpoints_and_next_seek_is_cold(setup):
    from app.scientific.individualized_state import IndividualizedMetricState
    from app.services.analysis.windows.stateful_replay import StatefulReplayStore
    client, _, windows, _, source, _, _ = setup
    store = StatefulReplayStore(windows.artifacts_dir)
    calls = []
    def advance(state, index):
        calls.append(index)
        state.processed_endpoint = index
        return index
    options = dict(check_cancelled=lambda: None,
                   validate_checkpoint=lambda state, index: state.processed_endpoint == index)
    seed = IndividualizedMetricState(origin_sample=0)
    store.replay({"fixture": "maintenance"}, 35, seed, advance, **options)
    assert list(windows.artifacts_dir.glob("replay-*.json"))
    before, hashes = protected_rows(windows.repository.database_path), source_hashes(source)
    assert client.post(ENDPOINT, json={}).status_code == 200
    assert not list(windows.artifacts_dir.glob("replay-*.json"))
    assert protected_rows(windows.repository.database_path) == before and source_hashes(source) == hashes
    calls.clear()
    store.replay({"fixture": "maintenance"}, 35, seed, advance, **options)
    assert calls == list(range(36))


def test_summary_and_selective_clear_preserve_unselected_categories(setup, tmp_path):
    from app.services.analysis.mri_registration_store import MriRegistrationStore

    client, recording, windows, runs, _, service, _ = setup
    mri_dir = tmp_path / "mri-registration"
    mri_dir.mkdir()
    mri_file = mri_dir / "subject-a.json"
    mri_file.write_text('{"ok": true}', encoding="utf-8")
    mri_store = MriRegistrationStore(mri_dir)
    mem_state = {"entries": 3, "bytes": 4096, "clears": 0}

    def clear_mem():
        mem_state["clears"] += 1
        mem_state["entries"] = 0
        mem_state["bytes"] = 0

    service.clear_preprocessing = clear_mem
    service._inspect_memory_caches = lambda: (mem_state["entries"], mem_state["bytes"])
    service._mri_registration_store = mri_store

    completed = runs.base.create(RunCreateRequest(
        recording_id=recording.id,
        analysis_type="official_algorithm",
        config=psd_config(recording),
    ))
    ready_window(client, recording)

    summary = client.get("/api/maintenance/cache/summary")
    assert summary.status_code == 200, summary.text
    data = summary.json()
    by_id = {item["id"]: item for item in data["categories"]}
    assert by_id["dynamic_windows"]["file_count"] == 2
    assert by_id["memory_caches"]["item_count"] == 3
    assert by_id["memory_caches"]["bytes"] == 4096
    assert by_id["mri_registration"]["file_count"] == 1
    assert by_id["mri_registration"]["default_selected"] is False
    assert by_id["run_reuse"]["item_count"] == 1
    assert data["busy"] is False
    assert data["protected_items"]

    # Memory-only clear leaves dynamic windows, MRI, and run reuse intact.
    res_mem = client.post(ENDPOINT, json={"categories": ["memory_caches"]})
    assert res_mem.status_code == 200, res_mem.text
    body = res_mem.json()
    assert body["cleared_categories"] == ["memory_caches"]
    assert body["cleared_memory_entries"] == 3
    assert body["freed_memory_bytes"] == 4096
    assert body["deleted_files"] == 0 and body["invalidated_runs"] == 0
    assert len(list(windows.artifacts_dir.iterdir())) == 2
    assert mri_file.exists()
    assert runs.repository.find_completed_cache(completed.cache_key) is not None

    # MRI-only clear removes only *.json under MRI cache directory.
    res_mri = client.post(ENDPOINT, json={"categories": ["mri_registration"]})
    assert res_mri.status_code == 200, res_mri.text
    assert res_mri.json()["deleted_mri_files"] == 1
    assert not mri_file.exists()
    assert len(list(windows.artifacts_dir.iterdir())) == 2
    assert runs.repository.find_completed_cache(completed.cache_key) is not None

    # Run-reuse-only invalidates completed run without deleting dynamic window files.
    res_reuse = client.post(ENDPOINT, json={"categories": ["run_reuse"]})
    assert res_reuse.status_code == 200, res_reuse.text
    assert res_reuse.json()["invalidated_runs"] == 1
    assert res_reuse.json()["deleted_files"] == 0
    assert len(list(windows.artifacts_dir.iterdir())) == 2
    assert runs.repository.find_completed_cache(completed.cache_key) is None

    # Legacy {} clears dynamic_windows + run_reuse + memory_caches but leaves MRI intact.
    mri_file.write_text('{"keep": true}', encoding="utf-8")
    res_legacy = client.post(ENDPOINT, json={})
    assert res_legacy.status_code == 200, res_legacy.text
    assert res_legacy.json()["deleted_windows"] == 1
    assert mri_file.exists()


def test_invalid_category_rejected_with_422(setup):
    client, *_ = setup
    assert client.post(ENDPOINT, json={"categories": ["recordings"]}).status_code == 422
    assert client.post(ENDPOINT, json={"categories": []}).status_code == 422


def test_backend_logs_and_temp_exports_summary_and_selective_clear(setup, tmp_path):
    import logging
    import threading
    from logging.handlers import RotatingFileHandler

    client, _, _, _, _, service, _ = setup
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    active_log = log_dir / "backend-active.log"
    old_log = log_dir / "backend-old.log.1"
    active_log.write_text("active", encoding="utf-8")
    old_log.write_text("old-log-data", encoding="utf-8")

    logger = logging.getLogger("brain_platform")
    handler = RotatingFileHandler(active_log, maxBytes=1024, backupCount=2, encoding="utf-8")
    logger.addHandler(handler)
    try:
        export_dir = tmp_path / "signal-exports"
        export_dir.mkdir()
        stale_dir = export_dir / "signal-stale"
        stale_dir.mkdir()
        stale_file = stale_dir / "export.zip"
        stale_file.write_bytes(b"zip-bytes")
        export_gate = threading.Lock()

        service._logs_dir = log_dir
        service._temp_exports_dir = export_dir
        service._export_gate = export_gate

        summary = client.get("/api/maintenance/cache/summary")
        assert summary.status_code == 200
        by_id = {item["id"]: item for item in summary.json()["categories"]}
        assert by_id["backend_logs"]["file_count"] == 1
        assert by_id["backend_logs"]["default_selected"] is False
        assert by_id["temp_exports"]["file_count"] == 1
        assert by_id["temp_exports"]["default_selected"] is True

        # Active export gate blocks temp_exports clear.
        assert export_gate.acquire(blocking=False)
        try:
            busy = client.post(ENDPOINT, json={"categories": ["temp_exports"]})
            assert busy.status_code == 409 and busy.json()["code"] == "CACHE_BUSY"
            assert stale_file.exists()
        finally:
            export_gate.release()

        # Clear inactive logs while keeping active RotatingFileHandler log file.
        res_logs = client.post(ENDPOINT, json={"categories": ["backend_logs"]})
        assert res_logs.status_code == 200
        assert res_logs.json()["deleted_log_files"] == 1
        assert not old_log.exists()
        assert active_log.exists()

        # Clear temp exports.
        res_temp = client.post(ENDPOINT, json={"categories": ["temp_exports"]})
        assert res_temp.status_code == 200
        assert res_temp.json()["deleted_temp_files"] == 1
        assert not stale_dir.exists()
    finally:
        logger.removeHandler(handler)
        handler.close()


def test_remaining_memory_cache_helpers_inspect_and_clear():
    from app.services.viewer.filter_checkpoint_cache import FilterCheckpointCache
    from app.services.recordings.recording_samples import WpfRecordingFactsCache

    fc = FilterCheckpointCache()
    fc.put(("rec-1",), 100, object())
    assert fc.stats()[0] == 1
    fc.clear()
    assert fc.stats() == (0, 0)

    wc = WpfRecordingFactsCache()
    assert wc.stats() == (0, 0)
    wc.clear()
