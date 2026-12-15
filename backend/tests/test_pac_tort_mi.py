"""Targeted scientific, surrogate/BH-FDR, and API tests for Phase 4 Tort MI PAC."""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pyedflib

from app.api.pac import router as pac_router
from app.scientific.primitives.pac import (
    PAC_ALGORITHM_VERSION,
    benjamini_hochberg_fdr,
    compute_pac_comodulogram,
    tort_modulation_index,
)
from app.services.analysis.pac_service import PacService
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


def test_tort_mi_reference_coupled_vs_uncoupled_and_bh_fdr():
    # Direct Tort MI reference check on analytic distribution
    phase = np.linspace(-math.pi + 1e-4, math.pi - 1e-4, 1800)
    amp_uniform = np.ones_like(phase)
    mi_unif, probs_unif, err_u = tort_modulation_index(phase, amp_uniform, n_bins=18)
    assert err_u is None and mi_unif is not None and mi_unif < 1e-6
    assert probs_unif is not None and len(probs_unif) == 18

    # Coupled synthetic signal: slightly phase-jittered 6 Hz theta modulating 32 Hz amplitude
    # (A strictly noiseless constant-frequency sinusoid remains phase-locked under circular shifts)
    sfreq = 200.0
    t = np.arange(int(20.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(123)
    theta_phase = 2.0 * np.pi * 6.0 * t + np.cumsum(0.05 * rng.standard_normal(t.size))
    slow = np.sin(theta_phase)
    mod_env = 0.5 * (1.0 + np.cos(theta_phase))
    fast_coupled = mod_env * np.sin(2.0 * np.pi * 32.0 * t)
    coupled_v = 15e-6 * (slow + 0.6 * fast_coupled + 0.1 * rng.standard_normal(t.size))
    uncoupled_v = 15e-6 * rng.standard_normal(t.size)

    res = compute_pac_comodulogram(
        np.column_stack([coupled_v, uncoupled_v]),
        sfreq,
        ("Coupled", "Uncoupled"),
        phase_freqs_hz=(6.0, 10.0),
        amp_freqs_hz=(14.0, 32.0, 95.0),  # 14 Hz overlaps 10 Hz (bw=20 -> 4..24 vs 9..11); 95 Hz violates Nyquist
        n_surrogates=100,
        random_seed=42,
    )
    assert res.algorithm_version == PAC_ALGORITHM_VERSION

    coupled = res.channels[0]
    # (6 Hz, 32 Hz) -> index [0][1]: strong significant coupling
    assert coupled.mi_matrix[0][1] is not None and coupled.mi_matrix[0][1] > 0.02
    assert coupled.p_value_matrix[0][1] is not None and coupled.p_value_matrix[0][1] < 0.05
    assert coupled.q_value_matrix[0][1] is not None and coupled.q_value_matrix[0][1] < 0.05
    assert coupled.significant_matrix[0][1] is True

    # Overlapping band (10 Hz phase vs 8 Hz amp -> [1][0]) -> null MI + PHASE_AMP_BAND_OVERLAP
    assert coupled.mi_matrix[1][0] is None
    assert coupled.unavailable_reason_matrix[1][0] == "PHASE_AMP_BAND_OVERLAP"

    # Nyquist exceeded (95 Hz amp -> [0][2]) -> null MI + NYQUIST_EXCEEDED
    assert coupled.mi_matrix[0][2] is None
    assert coupled.unavailable_reason_matrix[0][2] == "NYQUIST_EXCEEDED"

    # Uncoupled noise at (6 Hz, 32 Hz) -> non-significant
    uncoupled = res.channels[1]
    assert uncoupled.significant_matrix[0][1] is False

    # BH-FDR monotonicity check
    q = benjamini_hochberg_fdr([0.001, 0.02, 0.04, 0.50])
    assert q[0] <= q[1] <= q[2] <= q[3]
    assert all(0.0 <= val <= 1.0 for val in q)


def test_pac_bad_segment_cutting_and_http_api_provenance(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    sfreq = 200.0
    t = np.arange(int(20.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(9)
    sig = 15e-6 * (np.sin(2.0 * np.pi * 6.0 * t) + 0.5 * (1.0 + np.cos(2.0 * np.pi * 6.0 * t)) * np.sin(2.0 * np.pi * 32.0 * t))
    data = np.column_stack([sig, sig, 15e-6 * rng.standard_normal(t.size)])
    summary = recordings.create_imported_recording(
        "pac.edf", ".edf", _write_edf(tmp_path / "pac.edf", data, ("F3", "O1", "EOG1"), sfreq).read_bytes()
    )

    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    service = PacService(recordings, prep)
    app = FastAPI()
    app.include_router(pac_router)
    app.state.pac_service = service
    from app.core.api_contract import RequestContextMiddleware
    from app.services.workspace.audit import AuditService
    app.add_middleware(RequestContextMiddleware)
    app.state.audit_service = AuditService(recordings.database_path)
    client = TestClient(app)

    resp = client.post(
        f"/api/recordings/{summary.id}/pac/analyze",
        json={
            "start_s": 0.0,
            "window_s": 20.0,
            "channels": ["F3"],
            "phase_freqs_hz": [6.0],
            "amp_freqs_hz": [32.0],
            "n_surrogates": 50,
            "random_seed": 7,
        },
        headers={"X-Request-ID": "pac-real-audit"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["algorithm_version"] == PAC_ALGORITHM_VERSION
    assert body["channel_names"] == ["F3"]
    assert "EOG1" in body["excluded_non_cortical_channels"]
    assert body["provenance"]["fdr_method"] == "benjamini_hochberg"
    assert body["provenance"]["random_seed"] == 7
    assert body["channels"][0]["peak_phase_histogram"] is not None
    assert len(body["channels"][0]["peak_phase_histogram"]) == 18
    event, = app.state.audit_service.list_events(summary.id)
    assert event["action"] == "pac.analyze"
    assert event["request_id"] == "pac-real-audit"
    assert event["recording_id"] == summary.id
    assert event["parameters"] == dict(start_s=body["start_s"], end_s=body["end_s"], channels=1,
                                       n_surrogates=50, family_size=body["family_size"],
                                       algorithm_version=body["algorithm_version"])
