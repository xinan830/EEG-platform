"""Targeted tests for Phase 6B observation-space EEG Gaussian-HMM."""

from __future__ import annotations

from concurrent.futures import CancelledError
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pyedflib
from pydantic import ValidationError
import pytest

from app.api.gaussian_hmm import router as gaussian_hmm_router
from app.models.gaussian_hmm import GaussianHmmAnalyzeRequest
from app.scientific.primitives import (
    GAUSSIAN_HMM_ALGORITHM_VERSION,
    GAUSSIAN_HMM_MODEL_FAMILY,
    GaussianHmmUnavailableError,
    extract_band_envelope_bins,
    fit_gaussian_hmm,
    generate_envelope_bin_grid,
    hmm_parameter_count,
)
from app.services.analysis.gaussian_hmm_service import GaussianHmmService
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


def test_gaussian_hmm_request_validation_and_identifiability_gate():
    assert GaussianHmmAnalyzeRequest().n_iter == 500
    assert GaussianHmmAnalyzeRequest(n_iter=200).n_iter == 200
    with pytest.raises(ValidationError):
        GaussianHmmAnalyzeRequest(end_s=float("inf"))
    with pytest.raises(ValidationError):
        GaussianHmmAnalyzeRequest(n_iter=10)
    with pytest.raises(ValidationError):
        GaussianHmmAnalyzeRequest(random_seed=2**40)

    assert hmm_parameter_count(4, 10, "diag") == 3 + 12 + 40 + 40
    assert hmm_parameter_count(4, 10, "full") == 3 + 12 + 40 + 4 * 55

    # Short 12s recording with 3 channels + full covariance at K=8 cannot satisfy 3 * n_params
    sfreq = 200.0
    t = np.arange(int(12.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(5)
    data = 15e-6 * rng.standard_normal((t.size, 3))
    grid = generate_envelope_bin_grid(start_s=0.0, end_s=12.0, total_samples=t.size, sfreq_hz=sfreq, envelope_bin_ms=200.0)
    fset = extract_band_envelope_bins(data, sfreq, ("F3", "F4", "O1"), grid, band="alpha")
    with pytest.raises(GaussianHmmUnavailableError, match="3 倍"):
        fit_gaussian_hmm(fset, state_count=8, covariance_type="full", random_seed=42)


def test_gaussian_hmm_markov_recovery_lengths_isolation_permutation_and_convergence_gate():
    sfreq = 200.0
    t = np.arange(int(40.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(13)
    # Two Markov-like regimes: [0,20s) frontal alpha, [20,40s) occipital alpha, with a gap [18,22s) and short isolated run
    f_burst = np.where(t < 20.0, 24e-6 * np.sin(2.0 * np.pi * 10.0 * t), 3e-6 * np.sin(2.0 * np.pi * 10.0 * t)) + 2e-6 * rng.standard_normal(t.size)
    o_burst = np.where(t >= 20.0, 24e-6 * np.sin(2.0 * np.pi * 10.0 * t), 3e-6 * np.sin(2.0 * np.pi * 10.0 * t)) + 2e-6 * rng.standard_normal(t.size)
    data = np.column_stack([f_burst, f_burst * 0.95, o_burst, o_burst * 0.95])
    grid = generate_envelope_bin_grid(start_s=0.0, end_s=40.0, total_samples=t.size, sfreq_hz=sfreq, envelope_bin_ms=100.0)
    fset = extract_band_envelope_bins(
        data, sfreq, ("F3", "F4", "O1", "O2"), grid,
        band="alpha",
        bad_intervals_samples=(
            (int(18.0 * sfreq), int(21.0 * sfreq)),
            (int(22.4 * sfreq), int(30.0 * sfreq)),  # leaves a tiny short clean run in [21.0, 22.4s) -> RUN_TOO_SHORT_FOR_HMM
        ),
    )
    res1 = fit_gaussian_hmm(fset, state_count=2, covariance_type="diag", random_seed=42, restart_count=3, effective_bin_s=grid.effective_bin_s)
    res2 = fit_gaussian_hmm(fset, state_count=2, covariance_type="diag", random_seed=999, restart_count=3, effective_bin_s=grid.effective_bin_s)

    assert any(r == "RUN_TOO_SHORT_FOR_HMM" for r in res1.bin_reasons)
    assert res1.mean_ari == pytest.approx(1.0)
    np.testing.assert_allclose([s.emission_mean_uv for s in res1.states], [s.emission_mean_uv for s in res2.states], rtol=5e-2)
    assert len(res1.learned_transitions) == 2
    assert len(res1.empirical_transitions) == 2
    assert res1.aic > 0 or res1.aic < 0  # finite numeric AIC/BIC
    assert math_is_finite(res1.bic)

    # Hard convergence gate: monkeypatch _fit_single_hmm to simulate total non-convergence
    import app.scientific.primitives.gaussian_hmm as hmm_mod
    orig_fit = hmm_mod._fit_single_hmm
    hmm_mod._fit_single_hmm = lambda *a, **kw: None
    try:
        with pytest.raises(GaussianHmmUnavailableError, match="未在"):
            fit_gaussian_hmm(fset, state_count=2, restart_count=2)
    finally:
        hmm_mod._fit_single_hmm = orig_fit


def math_is_finite(v: float) -> bool:
    return bool(np.isfinite(v))


def test_gaussian_hmm_edf_isolation_cache_race_cancellation_and_api(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    sfreq = 200.0
    t = np.arange(int(36.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(31)
    f3 = np.where(t < 18.0, 22e-6 * np.sin(2.0 * np.pi * 10.0 * t), 4e-6 * rng.standard_normal(t.size)) + 1e-6 * rng.standard_normal(t.size)
    c3 = 10e-6 * np.sin(2.0 * np.pi * 10.0 * t) + 2e-6 * rng.standard_normal(t.size)
    p3 = np.where(t >= 18.0, 22e-6 * np.sin(2.0 * np.pi * 10.0 * t), 4e-6 * rng.standard_normal(t.size)) + 1e-6 * rng.standard_normal(t.size)
    eog = 15e-6 * rng.standard_normal(t.size)
    base = np.column_stack([f3, c3, p3, eog])
    mutated = base.copy()
    mutated[int(16 * sfreq):int(18 * sfreq), :3] = 4e-3

    s_base = recordings.create_imported_recording("hmm_b.edf", ".edf", _write_edf(tmp_path / "hmm_b.edf", base, ("F3", "C3", "P3", "EOG1"), sfreq).read_bytes())
    s_mut = recordings.create_imported_recording("hmm_m.edf", ".edf", _write_edf(tmp_path / "hmm_m.edf", mutated, ("F3", "C3", "P3", "EOG1"), sfreq).read_bytes())

    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    coord = ScientificComputeCoordinator()
    svc = GaussianHmmService(recordings, prep, compute_coordinator=coord)

    with pytest.raises(CancelledError):
        svc.analyze(s_base.id, GaussianHmmAnalyzeRequest(state_count=2), check_cancelled=lambda: (_ for _ in ()).throw(CancelledError()))

    req = GaussianHmmAnalyzeRequest(
        start_s=0.0, end_s=36.0, band="alpha", envelope_bin_ms=100.0, state_count=2, restart_count=2, compute_candidate_k=False,
        preprocessing={"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 300, "muscle_zscore_threshold": None, "manual_segments": [{"start_sample": int(16 * sfreq), "end_sample": int(18 * sfreq)}]}},
    )
    r_base = svc.analyze(s_base.id, req, request_id="hmm-base")
    r_mut = svc.analyze(s_mut.id, req, request_id="hmm-mut")
    assert r_base.algorithm_version == GAUSSIAN_HMM_ALGORITHM_VERSION
    assert r_base.model_family == GAUSSIAN_HMM_MODEL_FAMILY
    assert r_base.channels == ["F3", "C3", "P3"]
    assert "EOG1" in r_base.excluded_non_cortical_channels
    assert r_base.topomap_available is False
    assert r_base.convergence.converged is True
    assert r_base.provenance["hmm"]["model_family"] == GAUSSIAN_HMM_MODEL_FAMILY
    for b0, b1 in zip(r_base.bins, r_mut.bins, strict=True):
        assert b0.available == b1.available
        if b0.available:
            assert b0.state_id == b1.state_id

    # Cache hit deep copy + request_id refresh
    r_base.states[0].emission_mean_uv[0] = 999.0
    r_hit = svc.analyze(s_base.id, req, request_id="hmm-hit")
    assert r_hit.provenance["request_id"] == "hmm-hit"
    assert r_hit.states[0].emission_mean_uv[0] != 999.0

    # Invalidation during prepare_continuous prevents write-back and wires execution_context
    seen_ctx: list[object] = []
    orig_prep = prep.prepare_continuous

    def spy_prep(*args, **kwargs):
        seen_ctx.append(kwargs.get("execution_context"))
        svc.invalidate_recording(s_base.id)
        return orig_prep(*args, **kwargs)

    prep.prepare_continuous = spy_prep  # type: ignore[method-assign]
    svc.clear_caches()
    svc.analyze(s_base.id, req, request_id="hmm-race")
    assert seen_ctx and seen_ctx[0] is not None
    assert len(svc._cache) == 0

    prep.prepare_continuous = orig_prep  # type: ignore[method-assign]
    app = FastAPI()
    app.include_router(gaussian_hmm_router)
    app.state.gaussian_hmm_service = svc
    client = TestClient(app)
    http_resp = client.post(f"/api/recordings/{s_base.id}/gaussian-hmm/analyze", json={"band": "alpha", "state_count": 2, "restart_count": 2, "compute_candidate_k": False})
    assert http_resp.status_code == 200, http_resp.text
    assert http_resp.json()["model_family"] == GAUSSIAN_HMM_MODEL_FAMILY
