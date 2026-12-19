"""Scientific, numerical, and 4-way matrix tests for frequency-band 3D source localization and RMS summary."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
import mne
import numpy as np
import pytest

from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ
from app.scientific.contracts.preprocessing import ArtifactRejectionSpec
from app.scientific.primitives import (
    EXPECTED_HEMI_VERTICES,
    EXPECTED_TOTAL_VERTICES,
    STANDARD_19_EEG_CHANNELS,
    clear_source_operator_caches,
)
from app.scientific.primitives.source_forward_inverse import (
    _build_template_forward_operator_unchecked,
    _solve_template_sloreta_unchecked,
)
from app.services.preprocessing.artifact_inspection import inspect_recording_ica_components
from tests.test_source_localization_api import (
    _authorize_staged_assets,
    _build_test_app,
    _import_sample_recording,
    _montage_snapshots,
    _write_edf,
)


def _decode_f32(b64: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(b64), dtype="<f4")


def test_band_presets_and_validation_bounds(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    app, recordings, _, _ = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    client = TestClient(app)

    band_map = {name: (float(lo), float(hi)) for name, lo, hi in FREQUENCY_BANDS_HZ}
    ref_chs = [f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS]

    for band_id in ("delta", "theta", "alpha", "beta"):
        resp = client.post(
            f"/api/recordings/{rec.id}/source-localization/analyze",
            json={
                "start_s": 0.0,
                "end_s": 14.0,
                "montage_id": "m-ref",
                "selected_reference": "REF",
                "channel_names": ref_chs,
                "frequency_band": band_id,
            },
        )
        assert resp.status_code == 200, resp.text
        prov = resp.json()["provenance"]
        assert prov["frequency_band_id"] == band_id
        assert (prov["low_hz"], prov["high_hz"]) == band_map[band_id]

    for bad_payload in (
        {"frequency_band": "alpha", "low_hz": 1.0, "high_hz": 40.0},  # preset/bound mismatch
        {"low_hz": 0.2, "high_hz": 4.0},  # below 0.5 Hz
        {"low_hz": 40.0, "high_hz": 55.0},  # P2-01: above 45.0 Hz custom cap
        {"low_hz": 1.0, "high_hz": 46.0},  # P2-01: above 45.0 Hz custom cap
        {"low_hz": 8.0, "high_hz": 8.5},  # width < 1.0 Hz
        {"low_hz": 30.0, "high_hz": 40.0, "target_sfreq_hz": 80.0},  # Nyquist violation
    ):
        bad = client.post(
            f"/api/recordings/{rec.id}/source-localization/analyze",
            json={
                "start_s": 0.0,
                "end_s": 14.0,
                "montage_id": "m-ref",
                "selected_reference": "REF",
                "channel_names": ref_chs,
                **bad_payload,
            },
        )
        assert bad.status_code == 422


def test_rms_and_mean_summary_numerical_parity(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    clear_source_operator_caches()
    app, recordings, _, _ = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    client = TestClient(app)
    ref_chs = [f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS]

    r_rms = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={
            "start_s": 2.0,
            "end_s": 14.0,
            "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": ref_chs,
            "frequency_band": "alpha",
            "summary_mode": "rms",
        },
    )
    assert r_rms.status_code == 200, r_rms.text
    b_rms = r_rms.json()
    rms_arr = _decode_f32(b_rms["summary_rms_values_f32_b64"])
    mean_arr = _decode_f32(b_rms["summary_mean_values_f32_b64"])
    assert rms_arr.shape == (EXPECTED_TOTAL_VERTICES,)
    assert mean_arr.shape == (EXPECTED_TOTAL_VERTICES,)
    assert np.all(rms_arr >= mean_arr - 1e-6)
    np.testing.assert_array_equal(_decode_f32(b_rms["summary_values_f32_b64"]), rms_arr)
    assert b_rms["provenance"]["summary_mode"] == "rms"
    assert "RMS" in b_rms["provenance"]["summary_unit"]

    r_mean = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={
            "start_s": 2.0,
            "end_s": 14.0,
            "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": ref_chs,
            "frequency_band": "alpha",
            "summary_mode": "mean",
        },
    )
    assert r_mean.status_code == 200, r_mean.text
    b_mean = r_mean.json()
    np.testing.assert_allclose(_decode_f32(b_mean["summary_values_f32_b64"]), mean_arr, rtol=1e-6, atol=1e-6)
    assert b_mean["provenance"]["summary_mode"] == "mean"

    # Frame count invariance (P1-02): max_time_points in (1, 5, 12, 25) must yield identical RMS & Mean
    for n_frames in (1, 5, 12, 25):
        r_f = client.post(
            f"/api/recordings/{rec.id}/source-localization/analyze",
            json={
                "start_s": 2.0,
                "end_s": 14.0,
                "montage_id": "m-ref",
                "selected_reference": "REF",
                "channel_names": ref_chs,
                "frequency_band": "alpha",
                "max_time_points": n_frames,
            },
        )
        assert r_f.status_code == 200, r_f.text
        np.testing.assert_array_equal(_decode_f32(r_f.json()["summary_rms_values_f32_b64"]), rms_arr)
        np.testing.assert_array_equal(_decode_f32(r_f.json()["summary_mean_values_f32_b64"]), mean_arr)

    # Independent NumPy full-window verification against direct _solve_template_sloreta_unchecked
    from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec

    prep_svc = app.state.source_localization_service._offline_preprocessing
    target_rec = recordings.select_analysis_montage(rec, "m-ref")
    prepared = prep_svc.prepare_continuous(
        target_rec,
        preprocessing_spec=OfflinePreprocessingSpec(
            filter_spec=ScientificFilterSpec(8.0, 13.0, 50.0, scope="contiguous_clean_segments")
        ),
        low_hz=8.0,
        high_hz=13.0,
        notch_hz=50.0,
    )
    s0, s1 = int(2.0 * prepared.sfreq), int(14.0 * prepared.sfreq)
    sub_19 = np.asarray(prepared.data[s0:s1, :19], dtype=np.float64)
    asset_dir = Path(__file__).resolve().parents[1] / "app" / "assets" / "source_model"
    direct_res = _solve_template_sloreta_unchecked(
        sub_19, float(prepared.sfreq), STANDARD_19_EEG_CHANNELS, asset_dir=asset_dir, snr=3.0
    )
    direct_mean = np.mean(direct_res.scores, axis=1, dtype=np.float64)
    direct_rms = np.sqrt(np.mean(np.square(direct_res.scores, dtype=np.float64), axis=1, dtype=np.float64))
    np.testing.assert_allclose(mean_arr, direct_mean, rtol=1e-5, atol=1e-5)
    np.testing.assert_allclose(rms_arr, direct_rms, rtol=1e-5, atol=1e-5)


def test_synthetic_dual_band_known_source_separation(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    clear_source_operator_caches()
    asset_dir = Path(__file__).resolve().parents[1] / "app" / "assets" / "source_model"
    fwd_bundle = _build_template_forward_operator_unchecked(STANDARD_19_EEG_CHANNELS, asset_dir=asset_dir)
    positions_mm = np.asarray(fwd_bundle["src_rr_mri"], dtype=np.float64) * 1000.0

    # Pick a genuine LH occipital vertex (most posterior) and RH frontal vertex (most anterior)
    lh_pos = positions_mm[:EXPECTED_HEMI_VERTICES]
    rh_pos = positions_mm[EXPECTED_HEMI_VERTICES:]
    occ_idx = int(np.argmin(lh_pos[:, 1]))
    front_idx = EXPECTED_HEMI_VERTICES + int(np.argmax(rh_pos[:, 1]))

    sfreq = 250.0
    duration_s = 16.0
    t = np.arange(int(duration_s * sfreq), dtype=np.float64) / sfreq
    gain_surf = np.asarray(fwd_bundle["gain_surf"], dtype=np.float64)  # (19, 3 * n_sources), col +2 is normal

    lf_occ = gain_surf[:, 3 * occ_idx + 2]
    lf_front = gain_surf[:, 3 * front_idx + 2]
    lf_occ = lf_occ / max(float(np.max(np.abs(lf_occ))), 1e-12) * 25e-6
    lf_front = lf_front / max(float(np.max(np.abs(lf_front))), 1e-12) * 25e-6
    rng = np.random.default_rng(77)
    eeg_19 = (
        np.outer(np.sin(2.0 * np.pi * 10.0 * t), lf_occ)
        + np.outer(np.sin(2.0 * np.pi * 2.5 * t), lf_front)
        + rng.normal(0.0, 0.5e-6, size=(len(t), len(STANDARD_19_EEG_CHANNELS)))
    )

    from app.models.recording import RecordingSummary
    from app.persistence import connect_database
    from app.persistence.repositories.recording import RecordingRepository

    app, recordings, _, _ = _build_test_app(tmp_path)
    edf_path = _write_edf(tmp_path / "dual_band_dipoles.edf", eeg_19, STANDARD_19_EEG_CHANNELS, sfreq)
    rec = recordings.create_imported_recording(edf_path.name, ".edf", edf_path.read_bytes())
    snaps = _montage_snapshots(STANDARD_19_EEG_CHANNELS, tuple(rec.channel_types))
    recordings._catalog.delete(rec.id)
    with connect_database(recordings._catalog._database_path) as conn:
        RecordingRepository.insert_with_metadata(conn, RecordingSummary(**{**rec.__dict__, **snaps}))

    client = TestClient(app)
    ref_chs = [f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS]

    r_alpha = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 0.0, "end_s": 16.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": ref_chs, "frequency_band": "alpha"},
    )
    assert r_alpha.status_code == 200, r_alpha.text
    alpha_peak_pos = np.array(r_alpha.json()["peak_position_mm"], dtype=np.float64)
    assert np.linalg.norm(alpha_peak_pos - positions_mm[occ_idx]) < 25.0
    assert np.linalg.norm(alpha_peak_pos - positions_mm[occ_idx]) < np.linalg.norm(alpha_peak_pos - positions_mm[front_idx])

    r_delta = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 0.0, "end_s": 16.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": ref_chs, "frequency_band": "delta"},
    )
    assert r_delta.status_code == 200, r_delta.text
    delta_peak_pos = np.array(r_delta.json()["peak_position_mm"], dtype=np.float64)
    assert np.linalg.norm(delta_peak_pos - positions_mm[front_idx]) < 25.0
    assert np.linalg.norm(delta_peak_pos - positions_mm[front_idx]) < np.linalg.norm(delta_peak_pos - positions_mm[occ_idx])


def test_narrowband_gap_isolation_edge_guard_and_delta_duration_gate(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    clear_source_operator_caches()
    app, recordings, _, _ = _build_test_app(tmp_path)
    sfreq = 250.0
    t = np.arange(int(16.0 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(19)
    channels = (*STANDARD_19_EEG_CHANNELS, "M1", "EOG1")
    clean_data = np.column_stack([
        (20e-6 * np.sin(2.0 * np.pi * 10.0 * t + 0.1 * idx) + rng.normal(0.0, 2e-6, size=len(t)))
        for idx in range(len(channels))
    ])
    # Inject a huge burst at [6.0, 8.0) s so artifact_rejection(reject, 120uV) isolates it
    burst_data = clean_data.copy()
    burst_data[int(6.0 * sfreq) : int(8.0 * sfreq), :19] += 250e-6 * np.sin(2.0 * np.pi * 10.0 * t[int(6.0 * sfreq) : int(8.0 * sfreq), None])

    from app.models.recording import RecordingSummary
    from app.persistence import connect_database
    from app.persistence.repositories.recording import RecordingRepository

    def _import_arr(name: str, arr: np.ndarray) -> str:
        p = _write_edf(tmp_path / name, arr, channels, sfreq)
        rec = recordings.create_imported_recording(p.name, ".edf", p.read_bytes())
        snaps = _montage_snapshots(channels, tuple(rec.channel_types))
        recordings._catalog.delete(rec.id)
        with connect_database(recordings._catalog._database_path) as conn:
            RecordingRepository.insert_with_metadata(conn, RecordingSummary(**{**rec.__dict__, **snaps}))
        return rec.id

    rec_burst = _import_arr("burst.edf", burst_data)
    client = TestClient(app)
    ref_chs = [*[f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS], "M1-REF", "EOG1-REF"]

    r_alpha = client.post(
        f"/api/recordings/{rec_burst}/source-localization/analyze",
        json={
            "start_s": 0.0,
            "end_s": 16.0,
            "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": ref_chs,
            "frequency_band": "alpha",
            "max_time_points": 16,
            "preprocessing": {"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0}},
        },
    )
    assert r_alpha.status_code == 200, r_alpha.text
    reasons = [f["reason"] for f in r_alpha.json()["frames"] if not f["available"]]
    assert "FILTER_EDGE_TRANSIENT_GUARD" in reasons

    # Delta requires >= 8.0 s effective clean duration; 8s window with 1s edge trim on both sides leaves < 8s -> 409
    r_delta_short = client.post(
        f"/api/recordings/{rec_burst}/source-localization/analyze",
        json={
            "start_s": 0.0,
            "end_s": 8.0,
            "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": ref_chs,
            "frequency_band": "delta",
            "preprocessing": {"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0}},
        },
    )
    assert r_delta_short.status_code == 409
    assert r_delta_short.json()["code"] == "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA"


    # P1-01: Out-of-window bad segment ending at 9.90s must project remaining 0.15s Alpha guard into [10.0, 26.0)
    # P1-02: All sparse display frames inside a bad segment still succeeds with valid RMS/Mean when clean runs suffice
    # P1-03: Fragmented recording with raw clean_ratio >= 25% but post-trim effective_ratio < 20% must be rejected
    long_t = np.arange(int(26.0 * sfreq), dtype=np.float64) / sfreq
    long_clean = np.column_stack([
        (20e-6 * np.sin(2.0 * np.pi * 10.0 * long_t + 0.1 * idx) + rng.normal(0.0, 2e-6, size=len(long_t)))
        for idx in range(len(channels))
    ])
    # Out-of-window burst at [8.0, 9.0) s; find exact rejected gap end, then start window 0.10 s after it (inside 0.25 s Alpha guard)
    adj_burst = long_clean.copy()
    adj_burst[int(8.0 * sfreq) : int(9.0 * sfreq), :19] += 250e-6 * np.sin(2.0 * np.pi * 10.0 * long_t[int(8.0 * sfreq) : int(9.0 * sfreq), None])
    rec_adj = _import_arr("adj_burst.edf", adj_burst)
    from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
    prep_adj = app.state.source_localization_service._offline_preprocessing.prepare_continuous(
        recordings.select_analysis_montage(recordings.require_recording(rec_adj), "m-ref"),
        preprocessing_spec=OfflinePreprocessingSpec(
            filter_spec=ScientificFilterSpec(8.0, 13.0, 50.0, scope="contiguous_clean_segments"),
            artifact_rejection=ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=120.0),
        ),
        low_hz=8.0, high_hz=13.0, notch_hz=50.0,
        artifact_rejection_spec=ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=120.0),
    )
    gap_end_s = max(seg.end_sample for seg in prep_adj.artifact_intervals) / sfreq
    w_start = round(gap_end_s + 0.10, 4)
    r_adj = client.post(
        f"/api/recordings/{rec_adj}/source-localization/analyze",
        json={
            "start_s": w_start,
            "end_s": w_start + 16.0,
            "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": ref_chs,
            "frequency_band": "alpha",
            "max_time_points": 16,
            "preprocessing": {"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0}},
        },
    )
    assert r_adj.status_code == 200, r_adj.text
    adj_body = r_adj.json()
    assert adj_body["frames"][0]["available"] is False
    assert adj_body["frames"][0]["reason"] == "FILTER_EDGE_TRANSIENT_GUARD"
    assert adj_body["provenance"]["effective_clean_duration_s"] < 15.90

    # P1-02: 20s recording with burst [9.0, 11.0)s and max_time_points=1 (single slot at 10.0s inside gap)
    mid_burst = long_clean[: int(20.0 * sfreq)].copy()
    mid_burst[int(9.0 * sfreq) : int(11.0 * sfreq), :19] += 250e-6 * np.sin(2.0 * np.pi * 10.0 * long_t[int(9.0 * sfreq) : int(11.0 * sfreq), None])
    rec_mid = _import_arr("mid_burst.edf", mid_burst)
    r_zero_frames = client.post(
        f"/api/recordings/{rec_mid}/source-localization/analyze",
        json={
            "start_s": 0.0,
            "end_s": 20.0,
            "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": ref_chs,
            "frequency_band": "alpha",
            "max_time_points": 1,
            "preprocessing": {"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0}},
        },
    )
    assert r_zero_frames.status_code == 200, r_zero_frames.text
    zf_body = r_zero_frames.json()
    assert zf_body["frames"][0]["available"] is False
    assert zf_body["summary_rms_values_f32_b64"] is not None
    assert zf_body["summary_mean_values_f32_b64"] is not None

    # P1-03: Fragmented 20s Alpha recording: 3 short clean islands (~1.8s each -> 5.4s = 27% raw >= 20%, but < min_clean_run_s=2.5s -> 0% effective)
    frag = long_clean[: int(20.0 * sfreq)].copy()
    frag[:, :19] += 250e-6 * np.sin(2.0 * np.pi * 10.0 * long_t[: int(20.0 * sfreq), None])
    for s0_s, s1_s in ((1.0, 2.8), (6.0, 7.8), (11.0, 12.8)):
        frag[int(s0_s * sfreq) : int(s1_s * sfreq), :19] = long_clean[int(s0_s * sfreq) : int(s1_s * sfreq), :19]
    rec_frag = _import_arr("frag_alpha.edf", frag)
    r_frag = client.post(
        f"/api/recordings/{rec_frag}/source-localization/analyze",
        json={
            "start_s": 0.0,
            "end_s": 20.0,
            "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": ref_chs,
            "frequency_band": "alpha",
            "preprocessing": {"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0}},
        },
    )
    assert r_frag.status_code == 409
    assert r_frag.json()["code"] == "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA"

    # One surviving island clears Alpha's 3 s gate, but not 20% of 40 s.
    # Short islands lift the pre-trim ratio above 20% without adding usable data.
    mixed = np.tile(long_clean, (2, 1))[:int(40 * sfreq)].copy()
    burst = 250e-6 * np.sin(2 * np.pi * 10 * np.arange(len(mixed)) / sfreq)
    for left, right in ((2, 9), (13, 15), (19, 21), (25, 27), (31, 33)):
        burst[int(left * sfreq):int(right * sfreq)] = 0
    mixed[:, :19] += burst[:, None]
    rec_mixed = _import_arr("mixed_alpha.edf", mixed)
    from app.services.analysis import source_localization_service as service

    sample_runs = service.resample_clean_runs_and_sample_slots
    durations = []

    def record_durations(sub_data, valid_mask, **kwargs):
        window = sample_runs(sub_data, valid_mask, **kwargs)
        durations.append((valid_mask.sum() / sfreq, window.effective_clean_samples_orig / sfreq))
        return window

    monkeypatch.setattr(service, "resample_clean_runs_and_sample_slots", record_durations)
    ratio_response = client.post(
        f"/api/recordings/{rec_mixed}/source-localization/analyze",
        json={
            "start_s": 0.0, "end_s": 40.0, "montage_id": "m-ref",
            "selected_reference": "REF", "channel_names": ref_chs, "frequency_band": "alpha",
            "preprocessing": {"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0}},
        },
    )
    assert ratio_response.status_code == 409
    assert "最终有效样本比例不足" in ratio_response.json()["message"]
    [(raw_s, effective_s)] = durations
    assert raw_s >= 0.2 * 40
    assert 3.0 <= effective_s < 0.2 * 40


def test_four_way_ref_avg_preprocessing_matrix_with_alpha_ica(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    clear_source_operator_caches()
    app, recordings, offline, _ = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    client = TestClient(app)

    ref_chs = [*[f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS], "M1-REF", "EOG1-REF"]
    avg_chs = [*[f"{c}-AVG" for c in STANDARD_19_EEG_CHANNELS], "M1-AVG", "EOG1-AVG"]
    art_spec = ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=120.0)

    ica_payloads: dict[str, dict] = {}
    digests = {}
    for mid in ("m-ref", "m-avg"):
        insp = inspect_recording_ica_components(
            recordings,
            rec,
            low_hz=1.0,
            high_hz=50.0,
            notch_hz=50.0,
            artifact_rejection_spec=art_spec,
            offline_preprocessing=offline,
            montage_id=mid,
        )
        fp = insp["ica_fit_fingerprint"]
        decision = offline.ica_review_cache.save_review_decision(rec.id, fp, [0])
        assert decision["user_excluded_components"] == [0]
        encoded = json.dumps(decision, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digests[mid] = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        ica_payloads[mid] = {
            "artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0},
            "artifact_removal": {"enabled": True, "method": "ica_infomax", "ica_exclude_components": [0], "ica_fit_fingerprint": fp},
        }

    # 1 & 2: Prep OFF (REF vs AVG) -> RMS maps must match within 1e-4
    r_ref_off = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": ref_chs, "frequency_band": "alpha"},
    )
    r_avg_off = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-avg", "selected_reference": "AVG", "channel_names": avg_chs, "frequency_band": "alpha"},
    )
    assert r_ref_off.status_code == 200 and r_avg_off.status_code == 200
    assert float(np.max(np.abs(_decode_f32(r_ref_off.json()["summary_rms_values_f32_b64"]) - _decode_f32(r_avg_off.json()["summary_rms_values_f32_b64"])))) < 1e-4

    # 3 & 4: Prep ON (REF vs AVG) with 1-50 Hz reviewed ICA on Alpha (8-13 Hz)
    r_ref_on = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": ref_chs, "frequency_band": "alpha", "preprocessing": ica_payloads["m-ref"]},
    )
    r_avg_on = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-avg", "selected_reference": "AVG", "channel_names": avg_chs, "frequency_band": "alpha", "preprocessing": ica_payloads["m-avg"]},
    )
    assert r_ref_on.status_code == 200, r_ref_on.text
    assert r_avg_on.status_code == 200, r_avg_on.text
    for r_on, mid in ((r_ref_on, "m-ref"), (r_avg_on, "m-avg")):
        p_on = r_on.json()["provenance"]
        assert p_on["ica_applied"] is True
        assert p_on["ica_review_model_fingerprint"] == ica_payloads[mid]["artifact_removal"]["ica_fit_fingerprint"]
        assert p_on["ica_decision_digest"] == digests[mid]
        assert p_on["artifact_rejection_policy"] == "reject"
        assert 0.0 < p_on["effective_sample_ratio"] <= p_on["clean_sample_ratio"]
    assert float(np.max(np.abs(_decode_f32(r_ref_on.json()["summary_rms_values_f32_b64"]) - _decode_f32(r_ref_off.json()["summary_rms_values_f32_b64"])))) > 1e-4

    assert digests["m-ref"] != digests["m-avg"]
    ref_request = json.loads(r_ref_on.request.content)
    wrong_montage = client.post(
        r_ref_on.request.url.path, json={**ref_request, "preprocessing": ica_payloads["m-avg"]},
    )
    assert wrong_montage.status_code == 409
    assert wrong_montage.json()["code"] == "ICA_FIT_FINGERPRINT_MISMATCH"
    # Replay the cached request after the reviewer changes the excluded set.
    ref_fp = ica_payloads["m-ref"]["artifact_removal"]["ica_fit_fingerprint"]
    offline.ica_review_cache.save_review_decision(rec.id, ref_fp, [1])
    stale = client.post(r_ref_on.request.url.path, json=ref_request)
    assert stale.status_code == 409
    assert stale.json()["code"] == "ICA_REVIEW_DECISION_MISMATCH"

    # Phase 1 effective_evidence v1 contract: present and canonical input_digest is request_id-invariant
    ev_ref = r_ref_off.json()["provenance"]["effective_evidence"]
    assert ev_ref["schema_version"] == "effective-evidence-v1"
    assert ev_ref["effective_start_s"] >= 2.0 and ev_ref["effective_end_s"] <= 14.0
    assert ev_ref["selected_reference"] == "REF"
    assert ev_ref["effective_reference"] == "average_reference_projection"
    assert ev_ref["input_digest"] == r_ref_off.json()["provenance"]["input_digest"]
    assert len(ev_ref["effective_channels"]) == 19
    assert len(ev_ref["input_digest"]) == 64

    from app.services.analysis.effective_evidence import build_effective_evidence_v1
    ev_a = build_effective_evidence_v1(
        recording_id="r1", source_sha256="sha1", algorithm_id="psd", algorithm_version="v1",
        requested_start_s=10.0, requested_end_s=30.0, effective_start_s=10.0, effective_end_s=30.0,
        original_sfreq_hz=1000.0, effective_sfreq_hz=1000.0, effective_channels=["O1", "O2"],
        selected_reference="REF", effective_reference="REF", preprocessing_identity="p1",
        band_id="alpha", low_hz=8.0, high_hz=13.0, request_id="req-A",
    )
    ev_b = build_effective_evidence_v1(
        recording_id="r1", source_sha256="sha1", algorithm_id="psd", algorithm_version="v1",
        requested_start_s=10.0, requested_end_s=30.0, effective_start_s=10.0, effective_end_s=30.0,
        original_sfreq_hz=1000.0, effective_sfreq_hz=1000.0, effective_channels=["O1", "O2"],
        selected_reference="REF", effective_reference="REF", preprocessing_identity="p1",
        band_id="alpha", low_hz=8.0, high_hz=13.0, request_id="req-B",
    )
    assert ev_a["input_digest"] == ev_b["input_digest"]
