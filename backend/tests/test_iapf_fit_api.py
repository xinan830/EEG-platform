"""Saved IAPF diagnostics are bounded, immutable and selected in file time."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI

from app.api.results import router
from app.models.run import RunStatus
from app.services.analysis.results.iapf_fit import read_iapf_fit
from test_official_algorithm_runs import _request, _service

app = FastAPI()
app.include_router(router)
app.state.result_service = None


def _saved_fit(tmp_path, *, dynamic=False):
    base, recording_id = _service(tmp_path)
    run = base.create(_request(recording_id, "iapf", dynamic=dynamic))
    assert run.status == RunStatus.COMPLETED, run.error
    runs = SimpleNamespace(
        base=base, get=base.get, list_artifacts=base.list_artifacts,
        recordings=base.recordings, algorithm_runtime_registry=base.algorithm_runtime_registry,
    )
    return SimpleNamespace(runs=runs), run


def test_static_fit_preserves_curves_when_scalar_quality_is_rejected(tmp_path):
    service, run = _saved_fit(tmp_path)
    response = read_iapf_fit(service, run.run_id)
    assert response.status == "available"
    assert response.metadata.channel == "Fz"
    assert response.metadata.actual_range == {"start_s": 0, "end_s": 30}
    assert response.metadata.fit_status == "rejected"
    assert response.metadata.adopted_value_hz is None
    assert "model_fit_log10" in response.arrays
    assert sum(map(len, [*response.axes.values(), *response.arrays.values()])) <= 2048
    assert "observed_log10_psd" not in str(run.result_summary["metric"]["official"])


def test_dynamic_fit_selects_latest_completed_nonfuture_window_without_full_read(tmp_path, monkeypatch):
    service, run = _saved_fit(tmp_path, dynamic=True)
    monkeypatch.setattr(service.runs.base.artifacts, "read_npz",
                        lambda *_: pytest.fail("diagnostic loaded entire Run"))
    not_reached = read_iapf_fit(service, run.run_id, cursor_s=19.99)
    assert not_reached.status == "not_reached"
    assert not not_reached.arrays and not not_reached.axes
    for cursor, index in [(20, 0), (20.99, 0), (21, 1), (30, 10)]:
        fit = read_iapf_fit(service, run.run_id, cursor_s=cursor)
        assert fit.window_index == index
        assert fit.metadata.actual_range == {"start_s": index, "end_s": index + 20}
    for point in run.result_summary["metric"]["series"]:
        assert "iapf_fit" not in point


@pytest.mark.parametrize("dynamic", [False, True])
def test_api_cursor_validation_missing_run_and_corruption(tmp_path, monkeypatch, dynamic):
    service, run = _saved_fit(tmp_path, dynamic=dynamic)
    monkeypatch.setattr(app.state, "result_service", service)
    url = f"/api/runs/{run.run_id}/iapf-fit"
    params = {"cursor_s": 20} if dynamic else {}
    with TestClient(app) as client:
        assert client.get("/api/runs/missing/iapf-fit").status_code == 404
        assert client.get(url, params={"cursor_s": -1}).status_code == 422
        assert client.get(url, params={} if dynamic else {"cursor_s": 20}).status_code == 422
        assert client.get(url, params=params).status_code == 200
        artifact = service.runs.list_artifacts(run.run_id)[0]
        store = service.runs.base.artifacts
        if dynamic:
            index = store._read_window_index(artifact)
            chunk = index["chunks"][0] if index["format"].endswith("chunked") else index["windows"][0]
            path = store.root / chunk["path"]
        else:
            path = store.root / artifact.relative_path
        path.write_bytes(b"corrupt")
        response = client.get(url, params=params)
        assert response.status_code == 409
        assert response.json()["code"] == "ARTIFACT_INTEGRITY_FAILED"


def test_api_rejects_old_implementation_and_malformed_metadata_as_unavailable(tmp_path, monkeypatch):
    service, run = _saved_fit(tmp_path)
    original_get = service.runs.get
    monkeypatch.setattr(app.state, "result_service", service)
    with TestClient(app) as client:
        for change in ("identity", "declaration"):
            modified = original_get(run.run_id).model_copy(deep=True)
            if change == "identity":
                modified.result_summary["implementation_identity"] = "retired"
            else:
                modified.result_summary["metric"]["iapf_fit"].pop("axes")
            service.runs.get = lambda _, value=modified: value
            response = client.get(f"/api/runs/{run.run_id}/iapf-fit")
            assert response.status_code == 409
            assert response.json()["code"] == "IAPF_FIT_UNAVAILABLE"
