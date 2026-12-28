"""Full-history pages stay bounded and preserve saved values and quality evidence."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.run import RunStatus
from app.services.analysis.results.results import ResultService
from app.services.analysis.runs.artifacts import ArtifactIntegrityError
from app.services.analysis.window_evidence import encode_window_evidence_arrays
from app.services.workspace.validations import ValidationService
from test_run_queue import _queue, _request


def _saved_result(tmp_path, *, stft=False, rbp_evidence=False):
    queue, recording_id = _queue(tmp_path)
    run = queue.enqueue(_request(recording_id))
    count = 1796 if stft else 7
    windows = [{
        "start_s": float(i), "end_s": float(i + 5),
        "start_sample": i * 200, "end_sample": (i + 5) * 200,
        "state": "Rejected" if i == 0 else "Complete",
        "quality": "gate_failed" if i == 0 else "clean",
    } for i in range(count)]
    evidence = [{"window": i, "reason": "test-quality"} for i in range(count)]
    if stft:
        values = np.arange(count * 2 * 197, dtype=float).reshape(count, 2, 197)
        values[0] = np.nan
        arrays = {"power_linear": values, "power_db": values.copy(),
                  "axis_time_center_s": np.array([2., 3.]),
                  "axis_frequency_hz": np.arange(197) / 4 + 1}
        axes = {"time_center_s": {"array_key": "axis_time_center_s", "unit": "s"},
                "frequency_hz": {"array_key": "axis_frequency_hz", "unit": "Hz"}}
    else:
        arrays = {"alpha": np.arange(count * 2, dtype=float).reshape(count, 2),
                  "axis_time_s": np.arange(count) + 5., "axis_channel_index": np.arange(2)}
        axes = {"time_s": {"array_key": "axis_time_s", "unit": "s"},
                "channel_index": {"array_key": "axis_channel_index", "unit": "index"}}
    if rbp_evidence:
        evidence_rows = []
        for index in range(count):
            quality = {"C3-A2": {"status": "clean", "index": index}}
            evidence_rows.append({
                "spectral_evidence": {
                    "psd_uV2_per_hz": [float(index), None, float("inf")],
                    "channel_quality": quality,
                    "quality": {"by_channel": quality},
                },
                "extensions": {"channel_quality": {"by_channel": quality}},
            })
        arrays.update(encode_window_evidence_arrays(
            [SimpleNamespace(evidence=item) for item in evidence_rows],
            compact_spectral_evidence=True,
        ))
    else:
        arrays["window_evidence_json"] = np.asarray([
            json.dumps(item, ensure_ascii=False).encode("utf-8") for item in evidence
        ])
    artifact = queue.base.artifacts.write_npz(
        run.run_id, "spectrum", arrays, "V^2/Hz", window_ranges=windows,
    )
    structured = {
        "windows": windows, "axes": axes,
        "arrays": {key: {"shape": list(value.shape)} for key, value in arrays.items()
                   if not key.startswith("axis_") and not key.startswith("__")},
        "channel_order": ["O1"] if stft else ["F3", "O1"],
        "output": {"kind": "time_frequency" if stft else "algorithm_group"},
        "requested_range": {"start_s": 0., "end_s": count + 4.},
        "actual_range": {"start_s": 0., "end_s": count + 4.},
        "window_state_counts": {"Rejected": 1, "Complete": count - 1},
    }
    queue.repository.update_status(run.run_id, RunStatus.RUNNING)
    queue.repository.update_status(run.run_id, RunStatus.COMPLETED, result_summary={"structured": structured})
    service = ResultService(queue, ValidationService(queue.repository.database_path))
    return service, artifact, run.run_id, arrays, count


def test_rbp_preview_page_restores_private_psd_matrix_without_exposing_it(tmp_path):
    service, _, run_id, _, _ = _saved_result(tmp_path, rbp_evidence=True)

    preview = service.structured_preview_page(
        run_id, start_window=2, max_cells=8, array_keys=["alpha"],
    )["preview"]

    assert preview["windows"][0]["evidence"]["spectral_evidence"]["psd_uV2_per_hz"] == [
        2.0, None, None,
    ]
    assert "__window_evidence_psd" not in preview["arrays"]
    assert "__window_evidence_psd" not in preview["array_metadata"]


def _numeric_cells(preview):
    return sum(np.asarray(value).size for group in ("arrays", "axes") for value in preview[group].values())


def test_thirty_minute_stft_pages_exceed_one_million_total_cells_without_full_npz_reads(tmp_path, monkeypatch):
    service, artifact, run_id, arrays, count = _saved_result(tmp_path, stft=True)
    with pytest.raises(ValueError, match="exceeds"):
        service.structured_preview(run_id, max_cells=1_000_000)
    monkeypatch.setattr(service.runs.base.artifacts, "read_npz",
                        lambda *_: pytest.fail("page loaded the full numerical artifact"))
    offset = 0
    pages = []
    while offset is not None:
        page = service.structured_preview_page(run_id, start_window=offset, max_cells=100_000)
        preview = page["preview"]
        assert page["start_window"] == offset
        assert page["total_windows"] == count
        assert 0 < len(preview["windows"]) <= 128
        assert _numeric_cells(preview) <= 100_000
        assert preview["windows"][0]["evidence"]["window"] == offset
        assert preview["artifact"]["sha256"] == artifact.sha256
        pages.append(preview)
        offset = page["next_window"]
    values = np.concatenate([np.asarray(page["arrays"]["power_db"], dtype=float) for page in pages])
    np.testing.assert_allclose(values, arrays["power_db"], equal_nan=True)
    assert sum(len(page["windows"]) for page in pages) == count
    assert pages[-1]["windows"][-1]["end_s"] == 1800
    assert pages[0]["arrays"]["power_db"][0][0][0] is None


def test_rbp_pages_slice_only_outer_time_and_include_last_channel_and_window(tmp_path):
    service, _, run_id, arrays, count = _saved_result(tmp_path)
    pages = []
    offset = 0
    while offset is not None:
        page = service.structured_preview_page(run_id, start_window=offset, max_cells=8)
        preview = page["preview"]
        assert _numeric_cells(preview) <= 8
        assert preview["axes"]["channel_index"] == [0, 1]
        assert len(preview["axes"]["time_s"]) == len(preview["windows"])
        pages.append(preview)
        offset = page["next_window"]
    np.testing.assert_array_equal(
        np.concatenate([page["arrays"]["alpha"] for page in pages]), arrays["alpha"],
    )
    assert pages[-1]["windows"][-1]["evidence"]["window"] == count - 1
    assert pages[-1]["axes"]["time_s"][-1] == count + 4


def test_page_api_preserves_integrity_errors_and_rejects_invalid_bounds(tmp_path, monkeypatch):
    service, artifact, run_id, _, count = _saved_result(tmp_path)
    monkeypatch.setattr(app.state, "result_service", service)
    with TestClient(app) as client:
        url = f"/api/runs/{run_id}/structured-preview-page"
        assert client.get(url, params={"start_window": -1}).status_code == 422
        assert client.get(url, params={"start_window": count}).status_code == 409
        assert client.get(url, params={"max_cells": 1}).status_code == 409
        response = client.get(url, params={"max_cells": 8})
        assert response.status_code == 200
        assert response.json()["next_window"] == 2
        assert response.json()["preview"]["official"] is None
        index = service.runs.base.artifacts._read_window_index(artifact)
        chunk = index["chunks"][0] if index["format"].endswith("chunked") else index["windows"][0]
        path = service.runs.base.artifacts.root / chunk["path"]
        path.write_bytes(b"corrupted")
        response = client.get(url)
        assert response.status_code == 409
        assert response.json()["code"] == "ARTIFACT_INTEGRITY_FAILED"
    with pytest.raises(ArtifactIntegrityError):
        service.structured_preview_page(run_id)


@pytest.mark.parametrize("algorithm", ["rbp", "stft"])
def test_official_run_pages_match_existing_preview_and_preserve_current_contract(tmp_path, algorithm):
    from app.models.run import RunCreateRequest

    queue, recording_id = _queue(tmp_path)
    run = queue.enqueue(RunCreateRequest(
        recording_id=recording_id, analysis_type="official_algorithm", config={
            "algorithm_id": algorithm, "channel": "F3", "mode": "dynamic",
            "time": {"start_s": 0, "end_s": 10},
            "dynamic_window_s": 5, "refresh_step_s": 1,
        },
    ))
    assert queue.process_next().status is RunStatus.COMPLETED
    service = ResultService(queue, ValidationService(queue.repository.database_path))
    full = service.structured_preview(run.run_id)
    page = service.structured_preview_page(run.run_id)
    assert page["next_window"] is None
    assert page["preview"] == full


def test_compact_and_none_evidence_modes_and_array_filtering(tmp_path):
    from app.models.run import RunCreateRequest

    queue, recording_id = _queue(tmp_path)
    run = queue.enqueue(RunCreateRequest(
        recording_id=recording_id, analysis_type="official_algorithm", config={
            "algorithm_id": "rbp", "channel": "F3", "mode": "dynamic",
            "time": {"start_s": 0, "end_s": 10},
            "dynamic_window_s": 5, "refresh_step_s": 1,
        },
    ))
    assert queue.process_next().status is RunStatus.COMPLETED
    service = ResultService(queue, ValidationService(queue.repository.database_path))

    compact = service.structured_preview_page(run.run_id, evidence_mode="compact")
    assert compact["next_window"] is None
    for win in compact["preview"]["windows"]:
        if win["state"] == "Complete" and win["quality"] == "clean":
            assert "evidence" not in win

    none_page = service.structured_preview_page(run.run_id, evidence_mode="none", array_keys=["alpha"])
    assert set(none_page["preview"]["arrays"]) == {"alpha"}
    assert all("evidence" not in win for win in none_page["preview"]["windows"])


def test_stft_none_evidence_and_power_db_only_page_preserves_integrity(tmp_path, monkeypatch):
    service, artifact, run_id, arrays, count = _saved_result(tmp_path, stft=True)
    monkeypatch.setattr(app.state, "result_service", service)
    page = service.structured_preview_page(
        run_id, start_window=0, max_cells=500_000, evidence_mode="none", array_keys=["power_db"],
    )
    preview = page["preview"]
    assert set(preview["arrays"]) == {"power_db"}
    assert all("evidence" not in w for w in preview["windows"])
    np.testing.assert_allclose(np.asarray(preview["arrays"]["power_db"], dtype=float), arrays["power_db"][:len(preview["windows"])], equal_nan=True)
    with TestClient(app) as client:
        resp = client.get(
            f"/api/runs/{run_id}/structured-preview-page",
            params={"start_window": 0, "max_cells": 500_000, "evidence_mode": "none", "array_keys": "power_db"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert set(body["preview"]["arrays"]) == {"power_db"}
        assert all("evidence" not in w for w in body["preview"]["windows"])

    index = service.runs.base.artifacts._read_window_index(artifact)
    chunk = index["chunks"][0] if index["format"].endswith("chunked") else index["windows"][0]
    (service.runs.base.artifacts.root / chunk["path"]).write_bytes(b"corrupted")
    with pytest.raises(ArtifactIntegrityError):
        service.structured_preview_page(run_id, evidence_mode="none", array_keys=["power_db"])


def test_large_page_returns_more_than_128_windows_when_max_cells_allows(tmp_path):
    queue, recording_id = _queue(tmp_path)
    run = queue.enqueue(_request(recording_id))
    count = 300
    windows = [{
        "start_s": float(i), "end_s": float(i + 5),
        "start_sample": i * 200, "end_sample": (i + 5) * 200,
        "state": "Complete", "quality": "clean",
    } for i in range(count)]
    arrays = {
        "alpha": np.arange(count * 2, dtype=float).reshape(count, 2),
        "axis_time_s": np.arange(count) + 5.,
        "axis_channel_index": np.arange(2),
        "window_evidence_json": np.asarray([b'{"ok":true}'] * count),
    }
    queue.base.artifacts.write_npz(run.run_id, "spectrum", arrays, "V^2/Hz", window_ranges=windows)
    structured = {
        "windows": windows,
        "axes": {"time_s": {"array_key": "axis_time_s", "unit": "s"}, "channel_index": {"array_key": "axis_channel_index", "unit": "index"}},
        "arrays": {"alpha": {"shape": [count, 2]}},
        "channel_order": ["F3", "O1"],
        "output": {"kind": "algorithm_group"},
        "requested_range": {"start_s": 0., "end_s": count + 4.},
        "actual_range": {"start_s": 0., "end_s": count + 4.},
        "window_state_counts": {"Complete": count},
    }
    queue.repository.update_status(run.run_id, RunStatus.RUNNING)
    queue.repository.update_status(run.run_id, RunStatus.COMPLETED, result_summary={"structured": structured})
    service = ResultService(queue, ValidationService(queue.repository.database_path))
    page = service.structured_preview_page(run.run_id, start_window=0, max_cells=500_000, evidence_mode="compact")
    assert len(page["preview"]["windows"]) == count
    assert page["next_window"] is None
