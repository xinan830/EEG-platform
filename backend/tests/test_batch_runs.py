from pathlib import Path

import numpy as np
import pytest

from app.persistence import connect_database
from app.models.batch_run import BatchRunCreateRequest
from app.models.research_project import ProjectCreateRequest, SessionCreateRequest, SubjectCreateRequest
from app.services.analysis.runs.batch_runs import BatchProjectMembershipError, BatchRunService
from app.services.workspace.projects import ProjectService
from app.services.recordings.recordings import RecordingService
from app.bootstrap import build_builtin_registry
from app.services.analysis.runs.run_queue import PersistentRunQueue
from tests.access_fixtures import array_access_session
from app.main import app
from fastapi.testclient import TestClient
from app.models.run import RunStatus, StructuredRunError


class SyntheticRecordings(RecordingService):
    def open_access_session(self, recording, *, analysis_montage_id=None):
        time_s = np.arange(int((recording.duration_s or 10) * 200)) / 200
        values = (10e-6 * np.sin(2 * np.pi * 10 * time_s))[:, None]
        return array_access_session(recording, values, 200.0, ["F3"])


def _recording(service: RecordingService, name: str, channels: str, duration: float) -> str:
    item = service.create_recording(name, ".edf", name.encode())
    with connect_database(service.database_path) as connection:
        connection.execute("UPDATE recordings SET sfreq = 200, duration_s = ?, channels_json = ? WHERE id = ?", (duration, channels, item.id))
    return item.id


def _service(tmp_path: Path):
    database = tmp_path / "platform.sqlite3"
    recordings = SyntheticRecordings(tmp_path / "recordings", database)
    projects = ProjectService(database)
    queue = PersistentRunQueue(recordings, database, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    return recordings, projects, queue, BatchRunService(projects, queue, database)


def _project_with_sessions(recordings, projects, ids):
    project = projects.create(ProjectCreateRequest(name="Project"))
    subject = projects.create_subject(project.project_id, SubjectCreateRequest(local_code="S-1"))
    for recording_id in ids:
        projects.create_session(project.project_id, SessionCreateRequest(subject_id=subject.subject_id, recording_id=recording_id))
    return project


def test_batch_preflight_distinguishes_missing_channel_and_short_recording(tmp_path: Path):
    recordings, projects, queue, batches = _service(tmp_path)
    complete = _recording(recordings, "complete.edf", '["F3"]', 10)
    missing = _recording(recordings, "missing.edf", '["Fz"]', 10)
    short = _recording(recordings, "short.edf", '["F3"]', 5)
    project = _project_with_sessions(recordings, projects, [complete, missing, short])

    batch = batches.create(BatchRunCreateRequest(project_id=project.project_id, recording_ids=[complete, missing, short],
        config={"channels": ["F3"], "time": {"start_s": 0, "end_s": 10}}))
    queue.process_next()
    outcomes = {item.recording_id: item.outcome for item in batches.items(batch.batch_run_id)}

    assert outcomes[complete] == "completed"
    assert outcomes[missing] == "missing_channel"
    assert outcomes[short] == "insufficient_duration"


def test_batch_requires_project_recording_and_can_cancel_child(tmp_path: Path):
    recordings, projects, _queue, batches = _service(tmp_path)
    included = _recording(recordings, "included.edf", '["F3"]', 10)
    outside = _recording(recordings, "outside.edf", '["F3"]', 10)
    project = _project_with_sessions(recordings, projects, [included])

    with pytest.raises(BatchProjectMembershipError):
        batches.create(BatchRunCreateRequest(project_id=project.project_id, recording_ids=[outside]))
    batch = batches.create(BatchRunCreateRequest(project_id=project.project_id, recording_ids=[included],
        config={"channels": ["F3"], "time": {"start_s": 0, "end_s": 10}}, idempotency_key="batch-key"))
    assert batches.create(BatchRunCreateRequest(project_id=project.project_id, recording_ids=[included],
        config={"channels": ["F3"], "time": {"start_s": 0, "end_s": 10}}, idempotency_key="batch-key")).batch_run_id == batch.batch_run_id
    assert batches.cancel(batch.batch_run_id).status == "cancelled"
    assert batches.items(batch.batch_run_id)[0].outcome == "cancelled"


def test_research_quality_and_multi_window_stats_boundaries():
    from app.scientific.primitives.multi_window_stats import compare_condition_summaries, summarize_condition_windows
    from app.scientific.primitives.signal_quality import compute_line_noise_50hz_db, compute_union_mask

    assert int(np.count_nonzero(compute_union_mask(1000, [(100, 400), (300, 500)]))) == 400
    sig = np.random.default_rng(0).normal(0, 1e-6, size=2000)
    val, reason = compute_line_noise_50hz_db(sig, 500.0, effective_lowpass_hz=40.0)
    assert val is None and reason == "LOWPASS_TRUNCATES_LINE_BAND"

    from app.scientific.primitives.signal_quality import evaluate_channel_quality
    excluded, _ = evaluate_channel_quality(sig, None, 500.0, start_sample=0)
    assert excluded["raw_available_samples"] == len(sig) and excluded["effective_duration_s"] == 0

    s = summarize_condition_windows([1.0, 3.0, 5.0, None], [10.0, 10.0, 10.0, 0.0])
    assert (s.n_valid, s.n_excluded, s.mean, s.median, s.sample_std) == (3, 1, 3.0, 3.0, 2.0)
    assert compare_condition_summaries(s, s, metric_name="microstate_label", unit="label").status == "blocked"


def test_quality_spectrum_does_not_bridge_gaps_or_mix_display_windows():
    from app.scientific.primitives.signal_quality import evaluate_channel_quality, compute_line_noise_50hz_db

    rng = np.random.default_rng(41)
    fragments = rng.normal(size=301)
    fragments[150] = np.nan
    result, _ = evaluate_channel_quality(fragments, None, 128, start_sample=0)
    for metric in ("suspected_emg", "suspected_eog"):
        assert result[metric]["unavailable_reason"] == "INSUFFICIENT_SAMPLES"
        assert result[metric]["value"] is None

    raw = rng.normal(size=140 * 128)
    raw[64 * 256] = np.nan
    _, windows = evaluate_channel_quality(raw, None, 128, start_sample=128)
    assert len(windows) == 69
    for w in windows:
        start = w["start_sample"] - 128
        value, reason = compute_line_noise_50hz_db(raw[start:start+512], 128)
        assert w["raw_line_noise_reason"] == reason
        assert w["raw_line_noise_db"] == (round(value, 4) if value is not None else None)


def test_quality_dictionary_versioned_and_legacy_contract(monkeypatch):
    from app.services.analysis.signal_quality_service import SignalQualityService

    monkeypatch.setattr(app.state, "signal_quality_service", SignalQualityService(None, None), raising=False)
    client = TestClient(app)
    route = "/api/signal-quality/dictionary"
    payload = client.get(route + "?include_versions=true").json()
    assert payload["algorithm_version"] and payload["threshold_version"]
    assert payload["metrics"] == client.get(route).json()
    hints = [m for m in payload["metrics"] if m["id"] in ("suspected_emg", "suspected_eog")]
    assert len(hints) == 2 and all(m["window_s"] == 2 and m["step_s"] == 1 for m in hints)


def test_batch_api_returns_project_scoped_queue_items(tmp_path: Path):
    recordings, projects, queue, batches = _service(tmp_path)
    recording_id = _recording(recordings, "api.edf", '["F3"]', 10)
    project = _project_with_sessions(recordings, projects, [recording_id])

    class Worker:
        def wake(self):
            return None

    app.state.project_service, app.state.run_service = projects, queue
    app.state.batch_run_service, app.state.run_worker = batches, Worker()
    response = TestClient(app).post("/api/batch-runs", json={
        "project_id": project.project_id, "recording_ids": [recording_id],
        "config": {"channels": ["F3"], "time": {"start_s": 0, "end_s": 10}},
    })

    assert response.status_code == 202
    assert TestClient(app).get(f"/api/batch-runs/{response.json()['batch_run_id']}/items").json()[0]["outcome"] == "queued"


def test_batch_reports_gate_failed_and_failed_child_outcomes(tmp_path: Path):
    recordings, projects, queue, batches = _service(tmp_path)
    first = _recording(recordings, "gate.edf", '["F3"]', 10)
    second = _recording(recordings, "failed.edf", '["F3"]', 10)
    project = _project_with_sessions(recordings, projects, [first, second])
    batch = batches.create(BatchRunCreateRequest(project_id=project.project_id, recording_ids=[first, second],
        config={"channels": ["F3"], "time": {"start_s": 0, "end_s": 10}}))

    gate = queue.repository.claim_next_queued()
    assert gate is not None
    queue.repository.update_status(gate.run_id, RunStatus.GATE_FAILED,
        error=StructuredRunError(code="QUALITY_GATE_FAILED", message="quality", stage="analysis"))
    failed = queue.repository.claim_next_queued()
    assert failed is not None
    queue.repository.update_status(failed.run_id, RunStatus.FAILED,
        error=StructuredRunError(code="ANALYSIS_EXECUTION_FAILED", message="failed", stage="analysis"))

    outcomes = {item.recording_id: item.outcome for item in batches.items(batch.batch_run_id)}
    assert set(outcomes.values()) == {"gate_failed", "failed"}
