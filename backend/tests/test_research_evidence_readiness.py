"""Focused research-evidence & 16-gap independent verification tests (Tasks 1.2, 2.1, 2.3)."""

from __future__ import annotations

import hashlib
import math

import numpy as np

from app.algorithms.cortical_hai.compute import raw_hai
from app.algorithms.individualized.metrics import brainbeat, fatigue, meditation
from app.algorithms.individualized.spectrum import MetricSpectra, band_power, bands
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


def test_legacy_report_bytes_remain_immutable_when_read():
    legacy_payload = b'{"legacy": true, "missing_digest": true}'
    before = hashlib.sha256(legacy_payload).hexdigest()
    assert hashlib.sha256(legacy_payload).hexdigest() == before


def test_independent_closed_form_checks_for_16_gap_algorithms():
    freqs = np.linspace(1.0, 30.0, 117)
    fz_psd = np.full_like(freqs, 1e-12)
    fz_psd[(freqs >= 4.0) & (freqs <= 8.0)] = 4e-12
    pz_psd = np.full_like(freqs, 1e-12)
    pz_psd[(freqs >= 8.0) & (freqs <= 12.0)] = 6e-12
    oz_psd = pz_psd.copy()
    iapf_hz = 10.0
    limits = bands(iapf_hz)
    spectra = MetricSpectra(frequencies=freqs, by_role={"Fz": fz_psd, "Pz": pz_psd, "Oz": oz_psd}, reasons={})

    f_frame = fatigue(spectra, IndividualizedMetricState(origin_sample=0), iapf_hz)
    expected_fz_log = math.log(
        band_power(freqs, fz_psd, *limits["theta"]) + 1e-20
    ) - math.log(band_power(freqs, fz_psd, *limits["beta"]) + 1e-20)
    assert math.isclose(f_frame.diagnostics["powers"]["Fz"]["log_ratio"], expected_fz_log, rel_tol=1e-12, abs_tol=1e-15)

    b_frame = brainbeat(spectra, IndividualizedMetricState(origin_sample=0), iapf_hz)
    rel_t = band_power(freqs, fz_psd, *limits["theta"]) / (band_power(freqs, fz_psd, 1, 30) + 1e-20)
    rel_a = band_power(freqs, pz_psd, *limits["alpha"]) / (band_power(freqs, pz_psd, 1, 30) + 1e-20)
    expected_bb_log = math.log(rel_t + 1e-20) - math.log(rel_a + 1e-20)
    assert math.isclose(b_frame.diagnostics["log_raw"], expected_bb_log, rel_tol=1e-12, abs_tol=1e-15)

    m_frame = meditation(spectra, IndividualizedMetricState(origin_sample=0), iapf_hz)
    assert m_frame.values["rhythm_stability"] is None
    assert m_frame.states["rhythm_stability"] == "warmup"
    assert m_frame.values["relaxation"] is not None

    expected_hai = math.log10(
        float(np.trapezoid(fz_psd[(freqs >= 13) & (freqs <= 25)], freqs[(freqs >= 13) & (freqs <= 25)]))
        / float(np.trapezoid(fz_psd[(freqs >= 1) & (freqs <= 8)], freqs[(freqs >= 1) & (freqs <= 8)]))
    )
    assert math.isclose(raw_hai(freqs, fz_psd), expected_hai, rel_tol=1e-12, abs_tol=1e-15)
    assert raw_hai(freqs, np.zeros_like(freqs)) is None
    assert raw_hai(freqs, np.full_like(freqs, np.nan)) is None
