"""Targeted tests for Phase 6A exploratory band-limited envelope CAP."""

from __future__ import annotations

from concurrent.futures import CancelledError
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pyedflib
from pydantic import ValidationError
import pytest

from app.api.envelope_cap import router as envelope_cap_router
from app.models.envelope_cap import EnvelopeCapAnalyzeRequest
from app.scientific.primitives import (
    ENVELOPE_CAP_ALGORITHM_VERSION,
    EnvelopeCapUnavailableError,
    cluster_envelope_cap,
    extract_band_envelope_bins,
    generate_envelope_bin_grid,
    validate_envelope_band_and_filter,
)
from app.services.analysis.envelope_cap_service import EnvelopeCapService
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


def test_envelope_cap_request_validation_band_compatibility_and_grid_limits():
    with pytest.raises(ValidationError):
        EnvelopeCapAnalyzeRequest(end_s=float("inf"))
    with pytest.raises(ValidationError):
        EnvelopeCapAnalyzeRequest(envelope_bin_ms=float("nan"))
    with pytest.raises(ValidationError):
        EnvelopeCapAnalyzeRequest(random_seed=2**40)
    with pytest.raises(ValidationError):
        EnvelopeCapAnalyzeRequest(envelope_bin_ms=10.0)

    with pytest.raises(EnvelopeCapUnavailableError, match="FILTER_BAND_INCOMPATIBLE|未覆盖目标频段"):
        validate_envelope_band_and_filter("gamma", 200.0, 1.0, 40.0)
    with pytest.raises(EnvelopeCapUnavailableError, match="奈奎斯特"):
        validate_envelope_band_and_filter("gamma", 80.0, 1.0, 50.0)

    with pytest.raises(EnvelopeCapUnavailableError, match="超过上限"):
        generate_envelope_bin_grid(
            start_s=0.0, end_s=None, total_samples=1_000_000, sfreq_hz=200.0, envelope_bin_ms=20.0
        )


def test_envelope_cap_synthetic_states_constant_channel_gfp_and_permutation_invariance():
    sfreq = 200.0
    t = np.arange(int(30.0 * sfreq), dtype=np.float64) / sfreq
    # Frontal (F3, F4) alpha burst in [0, 15s); occipital (O1, O2) alpha burst in [15, 30s); Cz constant zero
    f_burst = np.where(t < 15.0, 25e-6 * np.sin(2.0 * np.pi * 10.0 * t), 2e-6 * np.sin(2.0 * np.pi * 10.0 * t))
    o_burst = np.where(t >= 15.0, 25e-6 * np.sin(2.0 * np.pi * 10.0 * t), 2e-6 * np.sin(2.0 * np.pi * 10.0 * t))
    data = np.column_stack([f_burst, f_burst, o_burst, o_burst, np.zeros_like(t)])
    grid = generate_envelope_bin_grid(start_s=0.0, end_s=30.0, total_samples=t.size, sfreq_hz=sfreq, envelope_bin_ms=100.0)
    fset = extract_band_envelope_bins(
        data, sfreq, ("F3", "F4", "O1", "O2", "Cz"), grid,
        band="alpha", bad_intervals_samples=((int(14.0 * sfreq), int(16.0 * sfreq)),),
    )
    assert len(fset.valid_runs) == 2
    assert any(not b.available and b.unavailable_reason == "EDGE_TRIMMED" for b in fset.bins)
    assert any(not b.available and b.unavailable_reason == "REJECTED_ARTIFACT_INTERVAL" for b in fset.bins)

    res1 = cluster_envelope_cap(fset, state_count=2, standardize_mode="channel_zscore", random_seed=42, effective_bin_s=grid.effective_bin_s)
    res2 = cluster_envelope_cap(fset, state_count=2, standardize_mode="channel_zscore", random_seed=109, effective_bin_s=grid.effective_bin_s)
    assert res1.excluded_constant_channel_count == 1
    assert res1.channel_scaling["excluded_channel_indices"] == [4]
    assert res1.mean_ari == pytest.approx(1.0)
    np.testing.assert_allclose([s.pattern_uv for s in res1.states], [s.pattern_uv for s in res2.states], rtol=1e-4)
    assert [c["state_count"] for c in res1.silhouette_candidates] >= [2]
    # Gap at 14-16s splits the two states; self-inclusive transitions never bridge across gap
    assert sum(t.outgoing_count for t in res1.transitions) == sum(b_end - b_start - 1 for b_start, b_end in fset.valid_runs)

    # GFP quantile selection marks low-GFP bins unavailable
    res_gfp = cluster_envelope_cap(
        fset, state_count=2, frame_selection_mode="gfp_quantile", gfp_quantile=0.5, random_seed=42, effective_bin_s=grid.effective_bin_s,
    )
    assert any(r == "BELOW_GFP_THRESHOLD" for r in res_gfp.bin_reasons_after_selection)


def test_envelope_cap_edf_isolation_sparse_topomap_cache_race_and_api(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    sfreq = 200.0
    t = np.arange(int(24.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(19)
    # Unilateral / sparse cortical montage (F3, C3, P3) + auxiliary EOG1 -> topomap must be disabled!
    f3 = np.where(t < 12.0, 22e-6 * np.sin(2.0 * np.pi * 10.0 * t), 4e-6 * rng.standard_normal(t.size))
    c3 = 10e-6 * np.sin(2.0 * np.pi * 10.0 * t) + 2e-6 * rng.standard_normal(t.size)
    p3 = np.where(t >= 12.0, 22e-6 * np.sin(2.0 * np.pi * 10.0 * t), 4e-6 * rng.standard_normal(t.size))
    eog = 15e-6 * rng.standard_normal(t.size)
    base = np.column_stack([f3, c3, p3, eog])
    mutated = base.copy()
    mutated[int(10 * sfreq):int(12 * sfreq), :3] = 4e-3

    s_base = recordings.create_imported_recording("cap_b.edf", ".edf", _write_edf(tmp_path / "cap_b.edf", base, ("F3", "C3", "P3", "EOG1"), sfreq).read_bytes())
    s_mut = recordings.create_imported_recording("cap_m.edf", ".edf", _write_edf(tmp_path / "cap_m.edf", mutated, ("F3", "C3", "P3", "EOG1"), sfreq).read_bytes())

    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    coord = ScientificComputeCoordinator()
    svc = EnvelopeCapService(recordings, prep, compute_coordinator=coord)

    with pytest.raises(CancelledError):
        svc.analyze(s_base.id, EnvelopeCapAnalyzeRequest(state_count=2), check_cancelled=lambda: (_ for _ in ()).throw(CancelledError()))

    req = EnvelopeCapAnalyzeRequest(
        start_s=0.0, end_s=24.0, band="alpha", envelope_bin_ms=100.0, state_count=2,
        preprocessing={"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 300, "muscle_zscore_threshold": None, "manual_segments": [{"start_sample": int(10 * sfreq), "end_sample": int(12 * sfreq)}]}},
    )
    r_base = svc.analyze(s_base.id, req, request_id="cap-base")
    r_mut = svc.analyze(s_mut.id, req, request_id="cap-mut")
    assert r_base.algorithm_version == ENVELOPE_CAP_ALGORITHM_VERSION
    assert r_base.channels == ["F3", "C3", "P3"]
    assert "EOG1" in r_base.excluded_non_cortical_channels
    assert r_base.topomap_available is False
    assert r_base.provenance["filter"]["scope"] == "contiguous_clean_segments"
    for b0, b1 in zip(r_base.bins, r_mut.bins, strict=True):
        assert b0.available == b1.available
        if b0.available:
            assert b0.gfp_uv == pytest.approx(b1.gfp_uv, rel=1e-12, abs=1e-12)

    # Cache hit deep copy + request_id refresh
    r_base.states[0].pattern_uv[0] = 999.0
    r_hit = svc.analyze(s_base.id, req, request_id="cap-hit")
    assert r_hit.provenance["request_id"] == "cap-hit"
    assert r_hit.states[0].pattern_uv[0] != 999.0

    # Invalidation during prepare_continuous prevents write-back and wires execution_context
    seen_ctx: list[object] = []
    orig_prep = prep.prepare_continuous

    def spy_prep(*args, **kwargs):
        seen_ctx.append(kwargs.get("execution_context"))
        svc.invalidate_recording(s_base.id)
        return orig_prep(*args, **kwargs)

    prep.prepare_continuous = spy_prep  # type: ignore[method-assign]
    svc.clear_caches()
    svc.analyze(s_base.id, req, request_id="cap-race")
    assert seen_ctx and seen_ctx[0] is not None
    assert len(svc._cache) == 0

    # Restore and test HTTP route
    prep.prepare_continuous = orig_prep  # type: ignore[method-assign]
    app = FastAPI()
    app.include_router(envelope_cap_router)
    app.state.envelope_cap_service = svc
    client = TestClient(app)
    http_resp = client.post(f"/api/recordings/{s_base.id}/envelope-cap/analyze", json={"band": "alpha", "state_count": 2})
    assert http_resp.status_code == 200, http_resp.text
    assert http_resp.json()["algorithm_version"] == ENVELOPE_CAP_ALGORITHM_VERSION
