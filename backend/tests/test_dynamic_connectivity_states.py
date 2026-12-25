"""Targeted tests for Phase 5 dynamic functional connectivity states (Tasks 1.1-4.3)."""

from __future__ import annotations

from concurrent.futures import CancelledError
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pyedflib
from pydantic import ValidationError
import pytest

from app.api.connectivity import router as connectivity_router
from app.models.dynamic_connectivity import DynamicConnectivityStatesRequest
from app.scientific.primitives.connectivity import ConnectivityUnavailableError
from app.scientific.primitives.dynamic_connectivity_clustering import cluster_connectivity_states
from app.scientific.primitives.dynamic_connectivity_windows import (
    DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
    WindowConnectivityRecord,
    extract_windowed_connectivity,
    generate_sample_grid,
)
from app.services.analysis.connectivity_service import ConnectivityService
from app.services.analysis.dynamic_connectivity_service import DynamicConnectivityService
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService


def _write_edf(path: Path, data_v: np.ndarray, ch_names: tuple[str, ...], sfreq: float) -> Path:
    n_ch = len(ch_names)
    with pyedflib.EdfWriter(str(path), n_ch, file_type=pyedflib.FILETYPE_EDFPLUS) as writer:
        for i, name in enumerate(ch_names):
            writer.setSignalHeader(i, {
                "label": name,
                "dimension": "uV",
                "sample_frequency": int(round(sfreq)),
                "physical_min": -5000.0,
                "physical_max": 5000.0,
                "digital_min": -32768,
                "digital_max": 32767,
                "transducer": "",
                "prefilter": "",
            })
        writer.writeSamples([data_v[:, i] * 1e6 for i in range(n_ch)])
    return path


def test_dynamic_connectivity_request_validation_and_sample_grid():
    with pytest.raises(ValidationError):
        DynamicConnectivityStatesRequest(start_s=10.0, end_s=5.0)
    with pytest.raises(ValidationError):
        DynamicConnectivityStatesRequest(window_s=10.0, step_s=12.0)
    with pytest.raises(ValidationError):
        DynamicConnectivityStatesRequest(state_count=9)
    with pytest.raises(ValidationError):
        DynamicConnectivityStatesRequest(end_s=float("inf"))
    with pytest.raises(ValidationError):
        DynamicConnectivityStatesRequest(window_s=float("nan"))
    with pytest.raises(ValidationError):
        DynamicConnectivityStatesRequest(random_seed=2**40)

    grid = generate_sample_grid(
        start_s=0.1, end_s=23.5, total_samples=5000, sfreq_hz=200.0, window_s=10.0, step_s=5.0
    )
    assert grid.start_sample == 20  # ceil(0.1 * 200)
    assert grid.window_samples == 2000
    assert grid.step_samples == 1000
    assert len(grid.windows) == 3  # [20..2020), [1020..3020), [2020..4020); [3020..5020) omitted
    assert grid.windows[-1][2] <= 4700

    with pytest.raises(ConnectivityUnavailableError, match="滑窗数量超过上限"):
        generate_sample_grid(
            start_s=0.0, end_s=None, total_samples=100_000, sfreq_hz=200.0, window_s=2.0, step_s=0.01
        )


def test_extract_windows_preserves_gaps_nonfinite_and_channel_basis():
    sfreq = 200.0
    t = np.arange(int(35.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(11)
    data = 15e-6 * rng.standard_normal((t.size, 3))
    data[2500:2510, 0] = np.nan  # lands in middle windows
    grid = generate_sample_grid(
        start_s=0.0, end_s=35.0, total_samples=t.size, sfreq_hz=sfreq, window_s=10.0, step_s=5.0
    )
    recs, chs = extract_windowed_connectivity(
        data, sfreq, ("F3", "F4", "O1"), grid,
        metric="plv", band="alpha",
        bad_intervals_samples=((0, 200),),  # hits window 0
    )
    assert chs == ("F3", "F4", "O1")
    assert recs[0].available is False and recs[0].unavailable_reason == "REJECTED_ARTIFACT_INTERVAL"
    assert any(not r.available and r.unavailable_reason == "NON_FINITE_SAMPLES" for r in recs)
    assert any(r.available for r in recs)


def test_clustering_known_states_zscore_gap_safe_transitions_and_stability():
    # Build 2 distinct network states (4 channels -> 6 upper-triangle edges) with a gap at index 3
    s1 = np.array([0.80, 0.80, 0.10, 0.10, 0.10, 0.50], dtype=np.float64)
    s2 = np.array([0.10, 0.10, 0.85, 0.85, 0.10, 0.50], dtype=np.float64)  # edge index 5 is constant 0.50!
    rng = np.random.default_rng(7)
    patterns = [s1, s1, s2, None, s2, s1, s2, s2]
    records: list[WindowConnectivityRecord] = []
    for idx, pat in enumerate(patterns):
        if pat is None:
            records.append(WindowConnectivityRecord(idx, idx * 1000, idx * 1000 + 2000, idx * 5.0, idx * 5.0 + 10.0, idx * 5.0 + 5.0, False, "REJECTED_ARTIFACT_INTERVAL", None, None, None, None))
        else:
            noisy = np.clip(pat + rng.normal(0.0, 0.01, size=6), 0.0, 1.0)
            noisy[5] = 0.50  # keep edge 5 strictly constant
            records.append(WindowConnectivityRecord(idx, idx * 1000, idx * 1000 + 2000, idx * 5.0, idx * 5.0 + 10.0, idx * 5.0 + 5.0, True, None, noisy, float(np.mean(noisy)), 5, 5))

    res = cluster_connectivity_states(
        records, 4, state_count=2, standardize_edges=True, random_seed=42, effective_step_s=5.0, effective_window_s=10.0
    )
    assert res.excluded_constant_edge_count == 1
    assert res.edge_scaling["applied"] is True
    assert res.edge_scaling["excluded_edge_indices"] == [5]
    assert len(res.edge_scaling["means"]) == 6
    assert len(res.edge_scaling["stds"]) == 6
    assert res.coverage_ratio == pytest.approx(7.0 / 8.0)
    assert res.mean_ari == pytest.approx(1.0)
    # Original-scale mean matrices preserve 0.50 at constant edge (2,3) even with standardize_edges=True
    for st in res.states:
        assert st.mean_matrix[2][3] == pytest.approx(0.50, abs=1e-6)
    # Gap at index 3 splits run [s2 at idx 2] and [s2 at idx 4], and transition count sums to 5 (0->1, 1->2, 4->5, 5->6, 6->7)
    total_transitions = sum(t.outgoing_count for t in res.transitions)
    assert total_transitions == 5
    assert len(res.silhouette_candidates) >= 1

    # Exactly two distinct patterns across 6 valid windows must produce K=2 silhouette candidate
    exact_two_recs = [
        WindowConnectivityRecord(i, i * 1000, i * 1000 + 2000, i * 5.0, i * 5.0 + 10.0, i * 5.0 + 5.0, True, None, s1 if i < 3 else s2, 0.4, 5, 5)
        for i in range(6)
    ]
    res_two = cluster_connectivity_states(exact_two_recs, 4, state_count=2, random_seed=42)
    assert [c["state_count"] for c in res_two.silhouette_candidates] == [2]


def test_dynamic_connectivity_http_api_cache_cancellation_and_static_intact(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    sfreq = 200.0
    t = np.arange(int(50.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(21)
    # First 25s: F3-F4 coupled alpha; next 25s: O1-O2 coupled alpha
    a1 = 20e-6 * np.sin(2.0 * np.pi * 10.0 * t)
    a2 = 20e-6 * np.sin(2.0 * np.pi * 10.0 * t + 0.3)
    f3 = np.where(t < 25.0, a1, 5e-6 * rng.standard_normal(t.size)) + 3e-6 * rng.standard_normal(t.size)
    f4 = np.where(t < 25.0, a2, 5e-6 * rng.standard_normal(t.size)) + 3e-6 * rng.standard_normal(t.size)
    o1 = np.where(t >= 25.0, a1, 5e-6 * rng.standard_normal(t.size)) + 3e-6 * rng.standard_normal(t.size)
    o2 = np.where(t >= 25.0, a2, 5e-6 * rng.standard_normal(t.size)) + 3e-6 * rng.standard_normal(t.size)
    aux = 10e-6 * rng.standard_normal(t.size)
    data = np.column_stack([f3, f4, o1, o2, aux])
    summary = recordings.create_imported_recording(
        "dyn.edf", ".edf", _write_edf(tmp_path / "dyn.edf", data, ("F3", "F4", "O1", "O2", "EOG1"), sfreq).read_bytes()
    )

    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    coord = ScientificComputeCoordinator()
    static_svc = ConnectivityService(recordings, prep)
    dyn_svc = DynamicConnectivityService(recordings, prep, compute_coordinator=coord)

    # Cooperative cancellation before execution
    with pytest.raises(CancelledError):
        dyn_svc.compute_states(summary.id, DynamicConnectivityStatesRequest(state_count=2), check_cancelled=lambda: (_ for _ in ()).throw(CancelledError()))

    app = FastAPI()
    app.include_router(connectivity_router)
    app.state.connectivity_service = static_svc
    app.state.dynamic_connectivity_service = dyn_svc
    client = TestClient(app)

    # Existing static connectivity endpoint remains unchanged
    static_resp = client.post(f"/api/recordings/{summary.id}/connectivity/window", json={"start_s": 0.0, "window_s": 20.0, "metric": "plv", "band": "alpha"})
    assert static_resp.status_code == 200
    assert "matrix" in static_resp.json()

    # Dynamic states endpoint
    req = {"start_s": 0.0, "end_s": 50.0, "metric": "plv", "band": "alpha", "window_s": 10.0, "step_s": 5.0, "state_count": 2, "random_seed": 42}
    r1 = client.post(f"/api/recordings/{summary.id}/connectivity/states", json=req)
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["algorithm_version"] == DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION
    assert b1["provenance"]["quality_policy"]["primitive_peak_amplitude_limit_uv"] is None
    assert b1["provenance"]["frequency_reduction"] == "arithmetic_mean_of_frequency_bin_estimates"
    assert b1["edge_weight_unit"] == "dimensionless [0,1]"
    assert b1["channels"] == ["F3", "F4", "O1", "O2"]
    assert "EOG1" in b1["excluded_non_cortical_channels"]
    assert len(b1["states"]) == 2
    assert b1["stability"]["repeat_count"] == 5
    assert b1["provenance"]["clustering"]["random_seed"] == 42

    # Deterministic rerun returns identical summary/states, deep-copy cache isolation, and fresh request_id
    r2 = client.post(f"/api/recordings/{summary.id}/connectivity/states", json=req)
    assert r2.status_code == 200
    assert r2.json()["states"] == b1["states"]

    cached_resp = dyn_svc.compute_states(summary.id, DynamicConnectivityStatesRequest(**req), request_id="req-A")
    cached_resp.states[0].mean_matrix[0][1] = 999.0
    cached_resp_2 = dyn_svc.compute_states(summary.id, DynamicConnectivityStatesRequest(**req), request_id="req-B")
    assert cached_resp_2.provenance["request_id"] == "req-B"
    assert cached_resp_2.states[0].mean_matrix[0][1] != 999.0

    # Delta band rejects 20s (< 25s minimum) and accepts 25s
    for endpoint, extra in (("window", {}), ("states", {"end_s": 50})):
        incompatible = client.post(f"/api/recordings/{summary.id}/connectivity/{endpoint}",
            json={"band": "gamma", "high_hz": 20, **extra})
        assert "FILTER_BAND_INCOMPATIBLE" in incompatible.text
    r_delta_short = client.post(f"/api/recordings/{summary.id}/connectivity/states", json={**req, "band": "delta", "window_s": 20.0, "step_s": 5.0})
    assert r_delta_short.status_code == 409
    assert r_delta_short.json()["code"] == "INSUFFICIENT_WINDOW_DURATION"
    r_delta_ok = client.post(f"/api/recordings/{summary.id}/connectivity/states", json={**req, "band": "delta", "window_s": 25.0, "step_s": 5.0})
    assert r_delta_ok.status_code == 200


def test_dynamic_connectivity_bad_segment_isolation_slice_offset_and_cache_race(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    sfreq = 200.0
    t = np.arange(int(50.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(77)
    base = np.column_stack([
        18e-6 * np.sin(2.0 * np.pi * 10.0 * t) + 3e-6 * rng.standard_normal(t.size),
        18e-6 * np.sin(2.0 * np.pi * 10.0 * t + 0.25) + 3e-6 * rng.standard_normal(t.size),
        12e-6 * rng.standard_normal(t.size),
    ])
    mutated = base.copy()
    # Mutate heavily inside [15s, 20s) rejected interval (within EDF physical range); accepted windows must stay identical
    mutated[int(15 * sfreq):int(20 * sfreq), :] = 4e-3

    s_base = recordings.create_imported_recording("b.edf", ".edf", _write_edf(tmp_path / "b.edf", base, ("F3", "F4", "O1"), sfreq).read_bytes())
    s_mut = recordings.create_imported_recording("m.edf", ".edf", _write_edf(tmp_path / "m.edf", mutated, ("F3", "F4", "O1"), sfreq).read_bytes())

    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    dyn_svc = DynamicConnectivityService(recordings, prep)

    req_payload = DynamicConnectivityStatesRequest(
        start_s=0.0, end_s=50.0, metric="plv", band="alpha", window_s=10.0, step_s=5.0, state_count=2,
        preprocessing={"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 300, "muscle_zscore_threshold": None, "manual_segments": [{"start_sample": int(15 * sfreq), "end_sample": int(20 * sfreq)}]}},
    )
    res_base = dyn_svc.compute_states(s_base.id, req_payload, request_id="r-base")
    res_mut = dyn_svc.compute_states(s_mut.id, req_payload, request_id="r-mut")

    assert res_base.provenance["filter"]["scope"] == "contiguous_clean_segments"
    # Two overlapping 10 s windows touch [15,20); usable supports span [0,15) and [20,50).
    assert res_base.provenance["effective_evidence"]["effective_clean_duration_s"] == 45
    for w_b, w_m in zip(res_base.windows, res_mut.windows, strict=True):
        assert w_b.available == w_m.available
        if w_b.available:
            assert w_b.mean_strength == pytest.approx(w_m.mean_strength, rel=1e-12, abs=1e-12)

    # Cache invalidation during prepare_continuous must prevent stale write-back, and execution_context is wired
    seen_contexts: list[object] = []
    orig_prepare = prep.prepare_continuous

    def spy_prepare(*args, **kwargs):
        seen_contexts.append(kwargs.get("execution_context"))
        dyn_svc.invalidate_recording(s_base.id)
        return orig_prepare(*args, **kwargs)

    prep.prepare_continuous = spy_prepare  # type: ignore[method-assign]
    dyn_svc.clear_caches()
    dyn_svc.compute_states(s_base.id, req_payload, request_id="r-race")
    assert seen_contexts and seen_contexts[0] is not None
    assert len(dyn_svc._cache) == 0


def test_dynamic_connectivity_nonzero_interval_matches_full_source_with_reordered_columns():
    sfreq = 200.0
    values = np.random.default_rng(12).normal(0, 10e-6, (10_000, 5))
    columns = [3, 1, 4]
    names = ("F3", "F4", "O1")
    grid = generate_sample_grid(start_s=7.003, end_s=37.11, total_samples=len(values),
                                sfreq_hz=sfreq, window_s=10.0, step_s=5.0)
    full, _ = extract_windowed_connectivity(values[:, columns], sfreq, names, grid, metric="plv")
    interval = values[grid.start_sample:grid.end_sample]
    assert np.shares_memory(interval, values)
    sliced, ordered = extract_windowed_connectivity(
        interval, sfreq, names, grid, metric="plv",
        data_offset_sample=grid.start_sample, channel_indices=columns,
    )
    assert grid.start_sample == 1401
    assert ordered == names
    for expected, actual in zip(full, sliced, strict=True):
        assert actual.available and expected.available
        assert (actual.start_sample, actual.end_sample) == (expected.start_sample, expected.end_sample)
        np.testing.assert_array_equal(actual.upper_edges, expected.upper_edges)


def test_clustering_preserves_small_but_distinct_float64_patterns(monkeypatch):
    records = []
    for i in range(6):
        edges = np.array([0.4, 0.5, 0.6]) + (4e-11 if i >= 3 else 0)
        records.append(WindowConnectivityRecord(i, i * 1000, i * 1000 + 2000,
                       i * 5.0, i * 5.0 + 10.0, i * 5.0 + 5.0,
                       True, None, edges, float(edges.mean()), 5, 5))
    result = cluster_connectivity_states(records, 3, state_count=2)
    assert [state.window_count for state in result.states] == [3, 3]
    assert result.states[0].mean_matrix != result.states[1].mean_matrix
    assert [candidate["state_count"] for candidate in result.silhouette_candidates] == [2]
    assert result.mean_ari == pytest.approx(1.0)

    # A numerically collapsed fit must not produce empty means / NaN summaries.
    monkeypatch.setattr("app.scientific.primitives.dynamic_connectivity_clustering._fit_kmeans",
                        lambda *args: np.zeros(6, dtype=np.int64))
    with pytest.raises(ConnectivityUnavailableError) as failure:
        cluster_connectivity_states(records, 3, state_count=2)
    assert failure.value.code == "DEGENERATE_STATE_CLUSTERS"
