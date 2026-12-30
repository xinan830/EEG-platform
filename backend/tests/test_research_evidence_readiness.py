"""Focused research-evidence & 16-gap independent verification tests (Tasks 1.2, 2.1, 2.3)."""

from __future__ import annotations

import math
from contextlib import closing

import numpy as np

from app.algorithms.cortical_hai.compute import raw_hai
from app.algorithms.individualized.metrics import brainbeat, fatigue, meditation
from app.algorithms.individualized.spectrum import MetricSpectra
from app.persistence import connect_database
from app.services.workspace.reports import ReportSnapshotService
from app.core.execution_snapshot_builder import build_execution_snapshot
from app.core.execution_snapshot_contract import SnapshotParamItem
from app.core.execution_snapshot_extractors import extract_signal_processing
from app.scientific.individualized_state import IndividualizedMetricState


def test_evidence_snapshot_preserves_missing_unknown_zero_and_failed_without_fabricating():
    sig = extract_signal_processing(preprocessing=None, filter_low_hz=1.0, filter_high_hz=50.0, notch_hz=50.0)

    unknown = build_execution_snapshot(
        effective_evidence={
            "recording_id": "rec-u",
            "algorithm_id": "psd",
            "algorithm_version": "v1",
            "requested_start_s": None,
            "requested_end_s": None,
            "effective_start_s": None,
            "effective_end_s": None,
            "effective_clean_duration_s": None,
            "effective_channels": ["F3"],
            "quality_status": "unknown",
        },
        algorithm_label="PSD 功率谱",
        signal_processing=sig,
        algorithm_params=[SnapshotParamItem("digest", "摘要", "—")],
        generated_at="2026-12-30T00:00:00Z",
    )
    assert unknown["reproducibility"]["source_sha256"] is None
    assert unknown["time_window"]["effective_clean_duration_s"] is None
    assert unknown["time_window"]["valid_coverage_ratio"] is None

    zero = build_execution_snapshot(
        effective_evidence={
            "recording_id": "rec-z",
            "algorithm_id": "rbp",
            "algorithm_version": "v4",
            "requested_start_s": 0.0,
            "requested_end_s": 30.0,
            "effective_start_s": 0.0,
            "effective_end_s": 30.0,
            "effective_clean_duration_s": 0.0,
            "effective_channels": ["F3"],
            "quality_status": "unavailable",
        },
        algorithm_label="RBP 相对频段功率",
        signal_processing=sig,
        generated_at="2026-12-30T00:00:00Z",
    )
    assert zero["overall_status"] == "error"
    assert zero["time_window"]["valid_coverage_ratio"] == 0.0


def test_legacy_report_bytes_remain_immutable_when_read(tmp_path):
    service = ReportSnapshotService(tmp_path / "legacy.sqlite3")
    payload = '{  "timebase_s": 10, "events": [] }'
    with closing(connect_database(service.database_path)) as db:
        db.execute("INSERT INTO report_snapshots VALUES (?, ?, ?, ?, ?)",
                   ("old", "rec", "legacy", "2025-01-01", payload))
        db.commit()
        report = service.get("rec", "old")
        assert report["payload"] == {"timebase_s": 10, "events": []}
        assert service.list_reports("rec") == [report]
        assert db.execute("SELECT payload_json FROM report_snapshots WHERE id='old'").fetchone()[0] == payload


def test_individualized_formulas_on_known_spectra():
    freqs = np.linspace(1.0, 30.0, 117)
    fz_psd = np.full_like(freqs, 1e-12)
    fz_psd[(freqs >= 4.0) & (freqs <= 8.0)] = 4e-12
    pz_psd = np.full_like(freqs, 1e-12)
    pz_psd[(freqs >= 8.0) & (freqs <= 12.0)] = 6e-12
    oz_psd = pz_psd.copy()
    iapf_hz = 10.0
    def integral(psd, low, high):
        # Uniform 0.25 Hz grid, inclusive bins and trapezoidal edge weights.
        values = psd[(freqs >= low) & (freqs <= high)]
        return .25 * (sum(values[1:-1]) + (values[0] + values[-1]) / 2)
    spectra = MetricSpectra(frequencies=freqs, by_role={"Fz": fz_psd, "Pz": pz_psd, "Oz": oz_psd}, reasons={})

    f_frame = fatigue(spectra, IndividualizedMetricState(origin_sample=0), iapf_hz)
    expected_fz_log = math.log(
        integral(fz_psd, 4, 8) + 1e-20
    ) - math.log(integral(fz_psd, 12, 30) + 1e-20)
    assert math.isclose(f_frame.diagnostics["powers"]["Fz"]["log_ratio"], expected_fz_log, rel_tol=1e-12, abs_tol=1e-15)

    b_frame = brainbeat(spectra, IndividualizedMetricState(origin_sample=0), iapf_hz)
    rel_t = integral(fz_psd, 4, 8) / (integral(fz_psd, 1, 30) + 1e-20)
    rel_a = integral(pz_psd, 8, 12) / (integral(pz_psd, 1, 30) + 1e-20)
    expected_bb_log = math.log(rel_t + 1e-20) - math.log(rel_a + 1e-20)
    assert math.isclose(b_frame.diagnostics["log_raw"], expected_bb_log, rel_tol=1e-12, abs_tol=1e-15)

    m_frame = meditation(spectra, IndividualizedMetricState(origin_sample=0), iapf_hz)
    assert m_frame.values["rhythm_stability"] is None
    assert m_frame.states["rhythm_stability"] == "warmup"
    alpha_share = integral(pz_psd, 9, 11) / integral(pz_psd, 1, 30)
    expected_relaxation = 100 / (1 + math.exp(-((alpha_share - .15) / .055)))
    assert math.isclose(m_frame.values["relaxation"], expected_relaxation, rel_tol=1e-12)

    expected_hai = math.log10(
        float(np.trapezoid(fz_psd[(freqs >= 13) & (freqs <= 25)], freqs[(freqs >= 13) & (freqs <= 25)]))
        / float(np.trapezoid(fz_psd[(freqs >= 1) & (freqs <= 8)], freqs[(freqs >= 1) & (freqs <= 8)]))
    )
    assert math.isclose(raw_hai(freqs, fz_psd), expected_hai, rel_tol=1e-12, abs_tol=1e-15)
    assert raw_hai(freqs, np.zeros_like(freqs)) is None
    assert raw_hai(freqs, np.full_like(freqs, np.nan)) is None
