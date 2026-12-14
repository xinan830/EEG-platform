"""Comprehensive v3 scientific regression and acceptance matrix tests for FOOOF / specparam."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyedflib
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from scipy.signal import welch as scipy_welch
from scipy.spatial import Delaunay

from app.api.specparam import router as specparam_router
from app.models.artifact_references import ChannelIdentitySelection, ChannelIdentityUpdate
from app.scientific.primitives.specparam_decompose import (
    SPECPARAM_PANEL_ALGORITHM_VERSION,
    SpecparamUnavailableError,
    _compute_clean_welch_psd_uv2,
    compute_specparam_decomposition,
)
from app.scientific.primitives.specparam_quality import DEFAULT_QUALITY_THRESHOLDS
from app.services.analysis.specparam_service import SpecparamService
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recording_channel_roles import save_recording_identities
from app.services.recordings.recordings import RecordingService


def _synthesize_aperiodic_plus_oscillations(
    *,
    sfreq: float = 200.0,
    duration_s: float = 30.0,
    n_channels: int = 4,
    exponent_target: float = 1.4,
    include_peaks: bool = True,
    seed: int = 13,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n_samples = int(round(duration_s * sfreq))
    freqs = np.fft.rfftfreq(n_samples, d=1.0 / sfreq)
    out = np.zeros((n_samples, n_channels), dtype=np.float64)
    t = np.arange(n_samples, dtype=np.float64) / sfreq
    power_exp = -0.5 * exponent_target
    for ch in range(n_channels):
        white = rng.standard_normal(n_samples)
        spec = np.fft.rfft(white)
        scale = np.zeros_like(freqs)
        pos = freqs > 0.5
        scale[pos] = freqs[pos] ** power_exp
        pink = np.fft.irfft(spec * scale, n=n_samples)
        pink = (pink / np.std(pink)) * 12e-6
        if include_peaks:
            alpha = 8e-6 * np.sin(2.0 * np.pi * 10.0 * t + ch * 0.4)
            beta = 4e-6 * np.sin(2.0 * np.pi * 20.0 * t + ch * 0.2)
            out[:, ch] = pink + alpha + beta
        else:
            out[:, ch] = pink
    return out


def _synthesize_knee_signal(*, sfreq: float = 200.0, duration_s: float = 120.0, n_channels: int = 4, seed: int = 21) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n_samples = int(round(duration_s * sfreq))
    freqs = np.fft.rfftfreq(n_samples, d=1.0 / sfreq)
    out = np.zeros((n_samples, n_channels), dtype=np.float64)
    for ch in range(n_channels):
        white = rng.standard_normal(n_samples)
        spec = np.fft.rfft(white)
        # PSD ~ 1 / (25 + f^2) -> knee=25, exp=2, f_knee=5 Hz
        amp_scale = np.where(freqs > 0.0, 1.0 / np.sqrt(25.0 + freqs ** 2), 0.0)
        sig = np.fft.irfft(spec * amp_scale, n=n_samples)
        out[:, ch] = (sig / np.std(sig)) * 15e-6
    return out


def _write_edf(path: Path, data_v: np.ndarray, channel_names: tuple[str, ...], sfreq: float) -> bytes:
    data_uv = data_v * 1e6
    with pyedflib.EdfWriter(str(path), len(channel_names), file_type=pyedflib.FILETYPE_EDFPLUS) as writer:
        headers = []
        for idx, ch in enumerate(channel_names):
            col = data_uv[:, idx]
            pmax = max(500.0, float(np.ceil(np.max(np.abs(col)) * 1.25)))
            headers.append({
                "label": ch,
                "dimension": "uV",
                "sample_frequency": sfreq,
                "physical_max": pmax,
                "physical_min": -pmax,
                "digital_max": 32767,
                "digital_min": -32768,
            })
        writer.setSignalHeaders(headers)
        writer.writeSamples([np.ascontiguousarray(data_uv[:, i], dtype=np.float64) for i in range(len(channel_names))])
    return path.read_bytes()


def test_welch_matches_scipy_within_1e_10():
    data_v = _synthesize_aperiodic_plus_oscillations(duration_s=20.0, n_channels=2)
    bad_mask = np.zeros(data_v.shape[0], dtype=bool)
    freqs, psd_uv2, nperseg, _, _, _, _ = _compute_clean_welch_psd_uv2(
        data_v, 200.0, bad_mask, DEFAULT_QUALITY_THRESHOLDS
    )
    f_sp, p_sp = scipy_welch(
        data_v[:, 0], fs=200.0, window="hann", nperseg=nperseg, noverlap=nperseg // 2, detrend="constant"
    )
    assert np.allclose(freqs, f_sp)
    rel_err = np.max(np.abs(psd_uv2[0] - p_sp * 1e12) / np.maximum(p_sp * 1e12, 1e-30))
    assert rel_err <= 1e-10


def test_duration_thresholds_7_9s_vs_8_0s_continuity_and_no_reliable_without_stability():
    data_v = _synthesize_aperiodic_plus_oscillations(duration_s=10.0, n_channels=2)
    res_79 = compute_specparam_decomposition(data_v[: int(7.9 * 200)], 200.0, ("F3", "F4"))
    res_80 = compute_specparam_decomposition(data_v[: int(8.0 * 200)], 200.0, ("F3", "F4"))
    for res in (res_79, res_80):
        assert res.welch_window_s == pytest.approx(4.0)
        assert res.channels[0].signal_quality == "insufficient_data"
        assert res.channels[0].reliable_peak_count == 0
        assert all(pk.quality_status != "reliable" for pk in res.channels[0].peaks)


def test_fixed_exponent_recovery_four_tier_quality_and_ci():
    exponents = []
    alpha_errs = []
    beta_errs = []
    both_recovered = 0
    for seed in (1234, 24, 106, 77, 99):
        data_v = _synthesize_aperiodic_plus_oscillations(duration_s=30.0, n_channels=4, exponent_target=1.4, seed=seed)
        res = compute_specparam_decomposition(
            data_v, 200.0, ("F3", "F4", "O1", "O2"),
            freq_min_hz=2.0, freq_max_hz=40.0, filter_low_hz=1.0, filter_high_hz=50.0,
        )
        for ch in res.channels:
            assert ch.signal_quality == "valid"
            assert ch.aperiodic_quality == "valid"
            assert ch.periodic_quality == "valid"
            assert ch.exponent is not None
            assert ch.exponent_ci_low is not None and ch.exponent_ci_high is not None
            assert ch.exponent_ci_low <= ch.exponent_ci_high
            exponents.append(ch.exponent)
            rel_cfs = [pk.center_freq_hz for pk in ch.peaks if pk.quality_status == "reliable"]
            a = [abs(cf - 10.0) for cf in rel_cfs if 9.0 <= cf <= 11.0]
            b = [abs(cf - 20.0) for cf in rel_cfs if 19.0 <= cf <= 21.0]
            if a and b:
                both_recovered += 1
                alpha_errs.append(min(a))
                beta_errs.append(min(b))

    assert abs(float(np.median(exponents)) - 1.4) <= 0.15
    assert both_recovered / 20.0 >= 0.95
    assert max(alpha_errs) <= 0.5 and max(beta_errs) <= 0.5


def test_knee_120s_recovery():
    data_v = _synthesize_knee_signal(duration_s=120.0, n_channels=4, seed=21)
    res = compute_specparam_decomposition(
        data_v, 200.0, ("F3", "F4", "O1", "O2"),
        freq_min_hz=2.0, freq_max_hz=40.0, aperiodic_mode="knee",
    )
    kfs = [ch.knee_freq_hz for ch in res.channels if ch.knee_freq_hz is not None]
    assert len(kfs) == 4
    rel_err = abs(float(np.median(kfs)) - 5.0) / 5.0
    assert rel_err <= 0.15


def test_pure_noise_and_transient_burst_false_positive_control():
    # Pure 1/f noise across 3 seeds x 8 channels = 24 channels
    reliable_channels = 0
    total_channels = 0
    for seed in (1234, 24, 106):
        noise_v = _synthesize_aperiodic_plus_oscillations(
            duration_s=30.0, n_channels=8, exponent_target=1.4, include_peaks=False, seed=seed
        )
        res = compute_specparam_decomposition(
            noise_v, 200.0, ("F3", "F4", "C3", "C4", "P3", "P4", "O1", "O2")
        )
        for ch in res.channels:
            total_channels += 1
            if ch.reliable_peak_count > 0:
                reliable_channels += 1
    assert (reliable_channels / total_channels) <= 0.05

    # 0.5s transient 10 Hz burst in 30s pure 1/f background must NOT be misclassified as reliable sustained peak
    burst_v = _synthesize_aperiodic_plus_oscillations(
        duration_s=30.0, n_channels=4, exponent_target=1.4, include_peaks=False, seed=55
    )
    t_burst = np.arange(int(0.5 * 200), dtype=np.float64) / 200.0
    burst_wave = (60e-6 * np.sin(2.0 * np.pi * 10.0 * t_burst))[:, None]
    burst_v[2000:2100, :] += burst_wave
    res_burst = compute_specparam_decomposition(burst_v, 200.0, ("F3", "F4", "O1", "O2"))
    misclassified = sum(
        1 for ch in res_burst.channels
        if any(pk.quality_status == "reliable" and 9.0 <= pk.center_freq_hz <= 11.0 for pk in ch.peaks)
    )
    assert misclassified == 0


def test_http_v3_channel_identity_delaunay_masking_and_cache_invalidation(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    data_v = _synthesize_aperiodic_plus_oscillations(duration_s=30.0, n_channels=4)
    edf_data = np.column_stack([data_v, np.zeros((data_v.shape[0], 4), dtype=np.float64)])
    summary = recordings.create_imported_recording(
        "sp_v3.edf", ".edf",
        _write_edf(tmp_path / "sp_v3.edf", edf_data, ("F3", "F4", "O1", "O2", "EOG1", "ECG1", "AUX1", "A1"), 200.0),
    )
    aux_only = recordings.create_imported_recording(
        "aux_only.edf", ".edf",
        _write_edf(
            tmp_path / "aux_only.edf",
            np.zeros((6000, 8), dtype=np.float64),
            ("EOG1", "LEOG", "ECG1", "EMG1", "CHIN", "AUX1", "TRIG", "GND"),
            200.0,
        ),
    )

    prep_service = OfflineScientificPreprocessingService.for_recordings(recordings)
    service = SpecparamService(recordings, prep_service)
    recordings.add_delete_listener(service.invalidate_recording)

    app = FastAPI()
    app.include_router(specparam_router)
    app.state.specparam_service = service
    app.state.recording_service = recordings
    app.state.offline_scientific_preprocessing_service = prep_service
    app.state.audit_service = SimpleNamespace(record=lambda *args, **kwargs: None)
    client = TestClient(app)

    resp = client.post(
        f"/api/recordings/{summary.id}/specparam/analyze",
        json={"start_s": 0.0, "window_s": 30.0, "freq_min_hz": 2.0, "freq_max_hz": 40.0},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["algorithm_version"] == SPECPARAM_PANEL_ALGORITHM_VERSION
    assert body["channel_names"] == ["F3", "F4", "O1", "O2"]
    for aux in ("EOG1", "ECG1", "AUX1", "A1"):
        assert aux in body["excluded_non_cortical_channels"]
    assert body["provenance"]["channel_identity_source"]

    # Verify 0 colored grid points outside Delaunay convex hull
    topo = body["exponent_topomap"]
    assert topo["available"] is True
    assert 0.0 < topo["spatial_coverage_ratio"] <= 1.0
    coords = np.array([[pt["x"], pt["y"]] for pt in topo["points"]], dtype=np.float64)
    tri = Delaunay(coords)
    axis = np.linspace(-1.0, 1.0, topo["grid_width"])
    gx, gy = np.meshgrid(axis, axis)
    outside_hull = tri.find_simplex(np.column_stack((gx.ravel(), gy.ravel()))) < 0
    flat_grid = np.array([v for row in topo["grid_values"] for v in row], dtype=object)
    assert all(val is None for val in flat_grid[outside_hull])

    auxiliary = client.post(f"/api/recordings/{aux_only.id}/specparam/analyze", json={"window_s": 30.0})
    assert auxiliary.status_code == 409
    assert auxiliary.json()["code"] == "INSUFFICIENT_CORTICAL_CHANNELS"

    for policy, scope, annotated, rejected in (
        ("reject", "A1", 0, 0), ("annotate", "F3", 1, 0), ("reject", "F3", 1, 1),
    ):
        artifact = {"policy": policy, "manual_segments": [{"start_sample": 800, "end_sample": 1600,
                    "channels": [scope]}], "peak_to_peak_uv": None, "muscle_zscore_threshold": None, "pad_s": 0}
        scoped = client.post(f"/api/recordings/{summary.id}/specparam/analyze", json={
            "freq_min_hz": 2.11, "freq_max_hz": 39.89, "preprocessing": {"artifact_rejection": artifact}})
        assert scoped.status_code == 200, scoped.text
        data = scoped.json()
        trace = data["provenance"]
        assert trace["annotated_bad_interval_count"] == annotated
        assert trace["rejected_bad_interval_count"] == rejected
        assert trace["artifact_policy"] == policy
        assert trace["filter"]["low_hz"] == 1
        assert trace["preprocessing"]["artifact_rejection"]["policy"] == policy
        assert trace["welch"]["duration_basis"] == "union_of_accepted_segments"
        assert trace["fit_parameters"]["requested_freq_min_hz"] == 2.11
        assert data["effective_freq_min_hz"] == data["freqs_hz"][0] == 2.25
        assert data["effective_freq_max_hz"] == data["freqs_hz"][-1] == 39.75
        assert data["effective_duration_s"] == (26 if rejected else 30)
        assert data["clean_segment_count"] == (11 if rejected else 14)

    # User explicit channel identity override takes precedence and invalidates cache
    save_recording_identities(
        recordings,
        recordings.require_recording(summary.id),
        ChannelIdentityUpdate(
            source_sha256=summary.source_sha256,
            channels=[ChannelIdentitySelection(name="AUX1", source_column=6, primary_type="eeg")],
        ),
    )
    resp_after = client.post(
        f"/api/recordings/{summary.id}/specparam/analyze",
        json={"start_s": 0.0, "window_s": 30.0, "freq_min_hz": 2.0, "freq_max_hz": 40.0},
    )
    assert resp_after.status_code == 200
    assert "AUX1" in resp_after.json()["channel_names"]


def test_full_scalp_topomap_rim_ci_bracketing_and_weak_peak_status():
    channels_19 = (
        "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8",
        "T7", "C3", "Cz", "C4", "T8",
        "P7", "P3", "Pz", "P4", "P8", "O1", "O2",
    )
    data_19 = _synthesize_aperiodic_plus_oscillations(
        duration_s=30.0, n_channels=len(channels_19), include_peaks=True, seed=77
    )
    res_19 = compute_specparam_decomposition(data_19, 200.0, channels_19)
    for ch in res_19.channels:
        if ch.success and ch.exponent_ci_low is not None and ch.exponent_ci_high is not None:
            assert ch.exponent_ci_low <= ch.exponent <= ch.exponent_ci_high

    from app.scientific.primitives.specparam_peak_validation import validate_candidate_peak
    from app.scientific.primitives.specparam_topomap import build_exponent_topomap
    from app.services.analysis.specparam_service import STANDARD_MONTAGE_NAME, resolve_montage_2d_coordinates

    topo_19 = build_exponent_topomap(
        res_19.channels,
        {c: c for c in channels_19},
        {},
        lambda: resolve_montage_2d_coordinates(STANDARD_MONTAGE_NAME),
        effective_duration_s=res_19.effective_duration_s,
    )
    assert topo_19["available"] is True
    assert topo_19["spatial_coverage_ratio"] == pytest.approx(1.0)

    # High-R^2 low_confidence channels (e.g. wide_exponent_ci) remain eligible for topomap,
    # while low-R^2, knee_out_of_range, or invalid channels are still excluded.
    low_ok_channels = [
        SimpleNamespace(channel="F3", signal_quality="valid", aperiodic_quality="low_confidence",
                        quality_flags=("wide_exponent_ci",), r_squared=0.92, success=True, exponent=1.4),
        SimpleNamespace(channel="F4", signal_quality="valid", aperiodic_quality="valid",
                        quality_flags=(), r_squared=0.95, success=True, exponent=1.4),
        SimpleNamespace(channel="O1", signal_quality="valid", aperiodic_quality="valid",
                        quality_flags=(), r_squared=0.95, success=True, exponent=1.4),
        SimpleNamespace(channel="O2", signal_quality="valid", aperiodic_quality="valid",
                        quality_flags=(), r_squared=0.95, success=True, exponent=1.4),
    ]
    sites_4 = {"F3": (-0.6, -0.6), "F4": (0.6, -0.6), "O1": (-0.6, 0.6), "O2": (0.6, 0.6)}
    assert build_exponent_topomap(low_ok_channels, {k: k for k in sites_4}, {}, lambda: sites_4)["available"] is True

    low_rsq_channels = [
        SimpleNamespace(channel="F3", signal_quality="valid", aperiodic_quality="low_confidence",
                        quality_flags=("wide_exponent_ci",), r_squared=0.50, success=True, exponent=1.4),
        *low_ok_channels[1:],
    ]
    assert build_exponent_topomap(low_rsq_channels, {k: k for k in sites_4}, {}, lambda: sites_4)["available"] is False

    knee_oob_channels = [
        SimpleNamespace(channel="F3", signal_quality="valid", aperiodic_quality="low_confidence",
                        quality_flags=("knee_out_of_range",), r_squared=0.95, success=True, exponent=1.4),
        *low_ok_channels[1:],
    ]
    assert build_exponent_topomap(knee_oob_channels, {k: k for k in sites_4}, {}, lambda: sites_4)["available"] is False

    invalid_ap_channels = [
        SimpleNamespace(channel="F3", signal_quality="valid", aperiodic_quality="invalid",
                        quality_flags=(), r_squared=0.95, success=True, exponent=1.4),
        *low_ok_channels[1:],
    ]
    assert build_exponent_topomap(invalid_ap_channels, {k: k for k in sites_4}, {}, lambda: sites_4)["available"] is False

    # Weak/unmatched peak in a 30s window (>=3 valid subwindows) should be low_confidence, not insufficient_data

    weak = validate_candidate_peak(
        original_log10=np.array([1.0, 1.02, 0.98, 1.01, 0.99]),
        modeled_log10=np.array([1.0, 1.0, 1.0, 1.0, 1.0]),
        center_freq_hz=7.3,
        power_log10=0.36,
        bandwidth_hz=1.03,
        peak_width_min_hz=1.0,
        peak_width_max_hz=8.0,
        effective_duration_s=30.0,
        signal_quality="valid",
        detected_cfs_per_block=[[], [], []],
    )
    assert weak["quality_status"] == "low_confidence"
