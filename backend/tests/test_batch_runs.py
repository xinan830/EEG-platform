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

    batch = batches.create(BatchRunCreateRequest(project_id=project.project_id, recording_ids=[complete, missing, short, complete],
        config={"channels": ["F3"], "time": {"start_s": 0, "end_s": 10}}))
    queue.process_next()
    items = batches.items(batch.batch_run_id)
    assert len(items) == 3
    outcomes = {item.recording_id: item.outcome for item in items}

    assert outcomes[complete] == "completed"
    assert outcomes[missing] == "missing_channel"
    assert outcomes[short] == "insufficient_duration"


def test_batch_requires_project_recording_and_can_cancel_child(tmp_path: Path):
    recordings, projects, queue, batches = _service(tmp_path)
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
    cancelled = batches.items(batch.batch_run_id)[0].run_id
    batches.retry(batch.batch_run_id)
    completed = queue.process_next()
    assert completed.parent_run_id == cancelled
    assert completed.status == RunStatus.COMPLETED
    batches.retry(batch.batch_run_id)
    assert [item.run_id for item in batches.items(batch.batch_run_id)] == [completed.run_id]
    assert queue.process_next() is None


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
    overlapping = summarize_condition_windows([1., 2.], [10., 10.], intervals_s=[(0., 10.), (5., 15.)])
    delta = compare_condition_summaries(overlapping, s, metric_name="psd", unit="uV^2/Hz")
    assert overlapping.trend_only and delta.status == "blocked" and delta.n_pairs == 0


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


def test_quality_joint_samples_spectra_and_electrode_pair():
    from scipy.signal import welch
    from app.scientific.primitives.quality_comparison import bridge_evidence, quality_preview
    from app.scientific.primitives.signal_quality import evaluate_channel_quality, detect_suspected_bridging

    rate = 200
    t = np.arange(10 * rate) / rate
    clean = np.random.default_rng(21).normal(0, 2e-6, len(t))
    raw = clean + 20e-6 * np.sin(2 * np.pi * 50 * t)
    raw[230] = 400e-6
    summary, windows = evaluate_channel_quality(raw, clean, rate, start_sample=600,
        rejected_intervals_rel=[(200, 800), (600, 1000)], processed_lowpass_hz=70)
    assert summary["effective_duration_s"] == 6 and summary["rejected_duration_s"] == 4
    assert summary["common_valid_samples"] == 1200
    assert windows[0]["rejected_ratio"] == .75 and windows[0]["coverage_delta_pp"] == -75
    assert "ptp_anomaly" in windows[0]["flags"]
    assert windows[0]["ptp_delta_uv"] == pytest.approx((np.ptp(clean[:200]) - np.ptp(raw[:200])) * 1e6)
    assert windows[0]["line_noise_delta_db"] is None
    assert windows[-1]["start_s"] == 9 and windows[-1]["end_s"] == 13
    def ratio(x):
        f, p = welch(x, fs=rate, nperseg=800, noverlap=400, window="hann")
        distance = abs(f - 50)
        return 10 * np.log10(p[distance <= 1].mean() / p[(distance >= 2) & (distance <= 4)].mean())
    assert windows[-1]["line_noise_delta_db"] == pytest.approx(ratio(clean[-800:]) - ratio(raw[-800:]), abs=.0001)
    assert summary["line_noise_delta_db"] == pytest.approx(ratio(clean[1000:]) - ratio(raw[1000:]), abs=.0001)
    raw[:400] = np.nan
    preview = quality_preview("F3", raw, clean, rate, (t >= 2) & (t < 5))
    assert preview["raw_uv"][0] is None and preview["processed_uv"][450] is None
    freq, psd = welch(raw[1000:] * 1e6, fs=rate, nperseg=400, noverlap=200, window="hann")
    np.testing.assert_allclose(preview["raw_psd_uv2_hz"], psd[freq <= 80])
    flat, cells = evaluate_channel_quality(np.zeros(800), np.full(800, np.nan), rate, start_sample=0)
    assert flat["flatline_ratio"] == 1 and cells[0]["processed_flatline"] is None
    assert cells[0]["raw_line_noise_db"] is None
    pair = detect_suspected_bridging(np.column_stack((clean, clean)), ["F3", "F4"])
    assert pair["F3"]["partner"] == "F4"
    ev = bridge_evidence(clean, clean, clean, -clean, 800, 400, [0, 0, 0], [0.1, 0, 0])
    assert ev["persistent_ratio"] == 1 and ev["template_distance_mm"] == 100
    assert ev["processed_r"] == pytest.approx(-1) and ev["difference_std_uv"] == 0


def test_quality_assess_http_and_private_exports(tmp_path, monkeypatch):
    import csv
    import hashlib
    import io
    import json
    from app.services.analysis.signal_quality_service import SignalQualityService
    from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService

    records, *_ = _service(tmp_path)
    rid = _recording(records, "private.edf", '["F3"]', 10)
    service = SignalQualityService(records, OfflineScientificPreprocessingService.for_recordings(records))
    monkeypatch.setattr(app.state, "signal_quality_service", service, raising=False)
    route = f"/api/recordings/{rid}/signal-quality/assess"
    client = TestClient(app)
    payload = dict(start_s=2, end_s=6, high_hz=40, preview_channel="F3")
    reply = client.post(route, json=payload)
    assert reply.status_code == 200, reply.text[:500]
    result = reply.json()
    assert result["channels"][0]["site"] == "F3"
    assert result["channels"][0]["windows"][0]["processed_line_noise_reason"] == "LOWPASS_TRUNCATES_LINE_BAND"
    assert len(result["preview"]["raw_uv"]) == 800
    assert max(result["preview"]["raw_uv"]) == pytest.approx(10)
    evidence = json.loads(result["evidence_json"])
    assert rid not in result["evidence_json"] and "private.edf" not in result["evidence_json"]
    assert evidence["csv_sha256"] == hashlib.sha256(result["csv_content"].encode()).hexdigest()
    rows = list(csv.DictReader(io.StringIO(result["csv_content"])))
    assert any(row["metric"] == "rms_delta_uv" and row["scope"] == "window" for row in rows)
    assert client.post(route, json=payload | {"preview_channel": "unknown"}).status_code == 422


def test_quality_reads_dedicated_eog_outside_eeg_montage(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app.services.analysis import signal_quality_service as quality
    from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService

    records, *_ = _service(tmp_path)
    rid = _recording(records, "test.edf", '["F3"]', 10)
    service = quality.SignalQualityService(records, OfflineScientificPreprocessingService.for_recordings(records))
    original = records.open_access_session

    def read(recording, *, raw_voltage_channels=False, **kwargs):
        if not raw_voltage_channels:
            return original(recording, **kwargs)
        t = np.arange(2000) / 200
        eog = -10e-6 * np.sin(2 * np.pi * 10 * t)
        return array_access_session(recording, eog[:, None], 200, ["VEOG"])

    role = SimpleNamespace(name="VEOG", identity=SimpleNamespace(primary_type="dedicated_eog"))
    monkeypatch.setattr(records, "open_access_session", read)
    monkeypatch.setattr(quality, "resolve_recording_roles", lambda *_: [role])
    res = service.assess(rid, quality.SignalQualityAssessRequest(start_s=2, end_s=6, high_hz=70))
    assert res.has_dedicated_eog and res.channel_names == ["F3"]
    assert res.channels[0].suspected_eog.reference_r == pytest.approx(-1)
    assert res.channels[0].suspected_eog.reference_channel == "VEOG"
