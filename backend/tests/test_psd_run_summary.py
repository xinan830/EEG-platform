"""Tests for full-run PSD summary aggregation, window evidence, and Run topomap support."""

from __future__ import annotations

import json
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.algorithm_runtime.contracts import OFFICIAL_ALGORITHM_RESULT_CONTRACT_VERSION
from app.bootstrap import build_builtin_registry
from app.main import app
from app.models.run import RunCreateRequest, RunStatus
from app.persistence import connect_database
from app.services.analysis.results.results import ResultService
from app.services.analysis.results.topomap import TopomapService
from app.services.analysis.runs.run_queue import PersistentRunQueue
from app.services.recordings.recordings import RecordingService
from app.services.workspace.validations import ValidationService
from tests.access_fixtures import array_access_session


class _MultiChannelRecordingService(RecordingService):
    def open_access_session(self, recording, *, analysis_montage_id=None, raw_unprojected=False):
        # This fixture exposes its already-projected test signals for either
        # source mode; accept the production reader's explicit preprocessing flag.
        sfreq = 200.0
        time_s = np.arange(int(14 * sfreq)) / sfreq
        values = np.column_stack([
            15e-6 * np.sin(2 * np.pi * 10.0 * time_s),
            20e-6 * np.sin(2 * np.pi * 10.5 * time_s),
            12e-6 * np.sin(2 * np.pi * 9.5 * time_s),
        ])
        return array_access_session(recording, values, sfreq, ["F3", "O1", "Pz"])

    def analysis_signal_provenance(self, recording):
        return {
            **super().analysis_signal_provenance(recording),
            "map_positions": {
                "F3": {"status": "available", "enabled": True, "x": -0.35, "y": 0.45},
                "O1": {"status": "available", "enabled": True, "x": -0.25, "y": -0.75},
                "Pz": {"status": "available", "enabled": True, "x": 0.0, "y": -0.45},
            },
        }


def _setup_psd_run(tmp_path):
    recordings = _MultiChannelRecordingService(tmp_path / "recordings", tmp_path / "psd_summary.sqlite3")
    rec = recordings.create_recording("psd_summary.edf", ".edf", b"psd-summary-source")
    with connect_database(recordings.database_path) as connection:
        connection.execute(
            'UPDATE recordings SET sfreq = 200, duration_s = 14, channels_json = \'["F3","O1","Pz"]\' WHERE id = ?',
            (rec.id,),
        )
    queue = PersistentRunQueue(
        recordings,
        recordings.database_path,
        tmp_path / "artifacts",
        algorithm_registry=build_builtin_registry(),
    )
    run = queue.enqueue(
        RunCreateRequest(
            recording_id=rec.id,
            analysis_type="official_algorithm",
            config={
                "algorithm_id": "psd",
                "channels": ["F3", "O1", "Pz"],
                "mode": "dynamic",
                "time": {"start_s": 0.0, "end_s": 14.0},
                "dynamic_window_s": 10.0,
                "refresh_step_s": 1.0,
                "low_hz": 1.0,
                "high_hz": 50.0,
                "notch_hz": 50.0,
            },
        )
    )
    completed = queue.process_next()
    assert completed is not None and completed.status == RunStatus.COMPLETED
    results = ResultService(queue, ValidationService(recordings.database_path))
    topomap = TopomapService(results, queue)
    return queue, results, topomap, completed, rec


def test_psd_summary_averages_valid_windows_and_preserves_units(tmp_path):
    queue, results, topomap, run, _rec = _setup_psd_run(tmp_path)

    summary = results.psd_summary(run.run_id)
    assert summary["status"] == "available"
    assert summary["aggregation"] == "mean_over_valid_dynamic_windows"
    assert summary["channel_order"] == ["F3", "O1", "Pz"]
    assert summary["axis_units"] == {"frequency_hz": "Hz"}
    assert summary["array_units"] == {"psd": "V^2/Hz", "band_share": "ratio"}
    assert summary["total_windows"] > 0
    assert summary["valid_windows"] == summary["total_windows"]

    artifact = queue.list_artifacts(run.run_id)[0]
    arrays = queue.base.artifacts.read_npz(artifact)
    expected_mean = np.mean(arrays["psd"], axis=0)
    assert np.allclose(np.asarray(summary["arrays"]["psd"], dtype=float), expected_mean, rtol=1e-9, atol=1e-18)

    preview = results.window_preview(run.run_id, cursor_sample=2000)
    assert preview["status"] == "available"
    assert preview["window_start_s"] == pytest.approx(0.0)
    assert preview["window_end_s"] == pytest.approx(10.0)
    assert preview["channel_order"] == ["F3", "O1", "Pz"]
    assert "extensions" in preview["evidence"]

    window_map = topomap.build_rbp_window(
        run.run_id, cursor_sample=2000, field_ids=["psd.band-mean-density.alpha"],
    )
    assert window_map.status == "ready"
    assert len(window_map.fields) == 1
    assert window_map.fields[0].unit == "V^2/Hz"

    summary_map = topomap.build_run_summary(
        run.run_id, field_ids=["psd.band-mean-density.alpha"],
    )
    assert summary_map.status == "ready"
    assert summary_map.window_start_s == pytest.approx(0.0)
    assert summary_map.window_end_s == pytest.approx(14.0)
    assert summary_map.fields[0].unit == "V^2/Hz"


def test_psd_summary_streams_window_sidecars_without_reading_full_npz(tmp_path, monkeypatch):
    queue, results, _topomap, run, _rec = _setup_psd_run(tmp_path)
    artifact = queue.list_artifacts(run.run_id)[0]
    expected_mean = np.mean(queue.base.artifacts.read_npz(artifact)["psd"], axis=0)

    def _forbid_full_npz(_artifact):
        raise AssertionError("dynamic psd_summary should stream sidecar windows without loading the full NPZ")

    def _forbid_window_rows(*_args, **_kwargs):
        raise AssertionError("dynamic psd_summary should aggregate whole sidecar chunks")

    monkeypatch.setattr(queue.base.artifacts, "read_npz", _forbid_full_npz)
    monkeypatch.setattr(queue.base.artifacts, "iter_windows", _forbid_window_rows)
    summary = results.psd_summary(run.run_id)
    assert summary["status"] == "available"
    assert summary["valid_windows"] == summary["total_windows"]
    assert np.allclose(np.asarray(summary["arrays"]["psd"], dtype=float), expected_mean, rtol=1e-12, atol=1e-18)


def test_psd_summary_excludes_rejected_windows_and_handles_unavailable_channels(tmp_path):
    queue, results, _topomap, run, _rec = _setup_psd_run(tmp_path)
    freqs = np.array([1.0, 2.0, 4.0, 8.0, 13.0, 30.0, 50.0], dtype=float)
    psd_matrix = np.array(
        [
            [[1e-12] * len(freqs), [np.nan] * len(freqs)],
            [[3e-12] * len(freqs), [np.nan] * len(freqs)],
            [[99e-12] * len(freqs), [np.nan] * len(freqs)],
        ],
        dtype=float,
    )
    synthetic = queue.enqueue(
        RunCreateRequest(
            recording_id=run.recording_id,
            analysis_type="official_algorithm",
            config={
                "algorithm_id": "psd",
                "channels": ["F3", "O1"],
                "mode": "dynamic",
                "time": {"start_s": 0.0, "end_s": 12.0},
                "dynamic_window_s": 10.0,
                "refresh_step_s": 1.0,
                "low_hz": 1.0,
                "high_hz": 50.0,
                "notch_hz": 50.0,
            },
        )
    )
    queue.base.artifacts.write_npz(
        synthetic.run_id,
        "official_algorithm",
        {"axis_frequency_hz": freqs, "psd": psd_matrix, "window_evidence_json": np.asarray(json.dumps([{}, {}, {}]))},
        "V^2/Hz",
        window_ranges=[
            {"start_sample": 0, "end_sample": 2000},
            {"start_sample": 200, "end_sample": 2200},
            {"start_sample": 400, "end_sample": 2400},
        ],
    )
    queue.repository.update_status(synthetic.run_id, RunStatus.RUNNING)
    queue.repository.update_status(
        synthetic.run_id,
        RunStatus.COMPLETED,
        actual_range={"start_s": 0.0, "end_s": 12.0},
        result_summary={
            "result_contract_version": OFFICIAL_ALGORITHM_RESULT_CONTRACT_VERSION,
            "structured": {
                "output": {"id": "psd", "kind": "frequency_series", "mode": "dynamic"},
                "channel_order": ["F3", "O1"],
                "requested_range": {"start_s": 0.0, "end_s": 12.0},
                "actual_range": {"start_s": 0.0, "end_s": 12.0},
                "axes": {"frequency_hz": {"array_key": "axis_frequency_hz", "unit": "Hz", "length": len(freqs)}},
                "arrays": {
                    "axis_frequency_hz": {"unit": "Hz", "shape": [len(freqs)]},
                    "psd": {"unit": "V^2/Hz", "shape": list(psd_matrix.shape)},
                },
                "windows": [
                    {"start_sample": 0, "end_sample": 2000, "start_s": 0.0, "end_s": 10.0, "state": "Complete", "quality": "clean"},
                    {"start_sample": 200, "end_sample": 2200, "start_s": 1.0, "end_s": 11.0, "state": "Complete", "quality": "clean"},
                    {"start_sample": 400, "end_sample": 2400, "start_s": 2.0, "end_s": 12.0, "state": "Rejected", "quality": "gate_failed"},
                ],
            }
        },
    )

    summary = results.psd_summary(synthetic.run_id)
    assert summary["status"] == "available"
    assert summary["quality"] == "partial"
    assert summary["total_windows"] == 3
    assert summary["valid_windows"] == 2
    assert summary["valid_windows_by_channel"] == {"F3": 2, "O1": 0}
    assert np.allclose(summary["arrays"]["psd"][0], [2e-12] * len(freqs))
    assert all(cell is None for cell in summary["arrays"]["psd"][1])


def test_topomap_summary_scope_rejects_cursor_query_via_http(tmp_path):
    queue, results, topomap, run, _rec = _setup_psd_run(tmp_path)
    original_results = app.state.result_service
    original_topomap = app.state.topomap_service
    app.state.result_service = results
    app.state.topomap_service = topomap
    try:
        client = TestClient(app)
        bad = client.get(
            f"/api/runs/{run.run_id}/topomap",
            params={"scope": "summary", "cursor_sample": 2000, "field_ids": ["psd.band-mean-density.alpha"]},
        )
        assert bad.status_code == 422

        ok_summary = client.get(f"/api/runs/{run.run_id}/psd-summary")
        assert ok_summary.status_code == 200
        assert ok_summary.json()["status"] == "available"

        ok_map = client.get(
            f"/api/runs/{run.run_id}/topomap",
            params={"scope": "summary", "field_ids": ["psd.band-mean-density.alpha"]},
        )
        assert ok_map.status_code == 200
        assert ok_map.json()["status"] == "ready"
    finally:
        app.state.result_service = original_results
        app.state.topomap_service = original_topomap
