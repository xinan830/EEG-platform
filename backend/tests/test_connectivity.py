"""Unit and HTTP contract tests for EEG functional connectivity."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyedflib
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.connectivity import router as connectivity_router
from app.models.connectivity import ConnectivityWindowRequest
from app.scientific.primitives.connectivity import (
    ConnectivityUnavailableError,
    compute_functional_connectivity,
    frequency_band_mask,
)
from app.services.analysis.connectivity_service import ConnectivityService
from app.services.analysis import connectivity_service as connectivity_service_module
from app.services.analysis.connectivity_service import _is_single_electrode_formula
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService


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


def test_wpli_suppresses_zero_lag_volume_conduction_while_coherence_and_plv_detect_it():
    rng = np.random.default_rng(42)
    sfreq = 200.0
    t = np.arange(int(10 * sfreq), dtype=np.float64) / sfreq
    src = sum(8e-6 * np.sin(2.0 * np.pi * f * t) for f in (8.5, 9.5, 10.5, 11.5, 12.5))
    ch_a = src + 0.5e-6 * rng.standard_normal(t.size)
    ch_b = 0.8 * src + 0.5e-6 * rng.standard_normal(t.size)
    data_v = np.column_stack([ch_a, ch_b])

    # Pure noiseless zero-lag check for exact wPLI = 0
    pure_v = np.column_stack([src, 0.8 * src])
    wpli_pure = compute_functional_connectivity(pure_v, sfreq, ("F3", "F4"), metric="wpli", band="alpha")
    assert wpli_pure.matrix[0, 1] < 1e-6

    coh = compute_functional_connectivity(data_v, sfreq, ("F3", "F4"), metric="coherence", band="alpha")
    plv = compute_functional_connectivity(data_v, sfreq, ("F3", "F4"), metric="plv", band="alpha")
    assert coh.matrix[0, 1] > 0.99
    assert plv.matrix[0, 1] > 0.99


def test_connectivity_formula_gate_accepts_electrodes_and_rejects_bipolar_name_aliases():
    assert _is_single_electrode_formula("EEG Fz-AVG", {
        "positive": "Fz", "negative_kind": "mean", "negative_labels": ["A1", "A2"],
    })
    assert _is_single_electrode_formula("O1", {
        "positive": "O1", "negative_kind": "originalhardwarereference", "negative_labels": [],
    })
    assert not _is_single_electrode_formula("Fz-AVG", {
        "positive": "Fz", "negative_kind": "channel", "negative_labels": ["Cz"],
    })
    assert not _is_single_electrode_formula("Fz-AVG", {
        "positive": "Fz", "negative_kind": "specifiedpair", "negative_labels": ["A1", "A2"],
    })


@pytest.mark.parametrize("mixed", [False, True])
def test_connectivity_service_checks_whole_reference_before_preprocessing(monkeypatch, mixed):
    sfreq = 200.0
    rng = np.random.default_rng(19)
    channels = ("Fz-AVG", "Cz-AVG", "Fz-REF", "O1", "O2")
    formulas = [
        {"name": "Fz-AVG", "positive": "Fz", "negative_kind": "Mean", "negative_labels": ["A1", "A2"]},
        {"name": "Cz-AVG", "positive": "Cz", "negative_kind": "Channel", "negative_labels": ["Fz"]},
        {"name": "Fz-REF", "positive": "Fz", "negative_kind": "OriginalHardwareReference", "negative_labels": []},
        {"name": "O1", "positive": "O1", "negative_kind": "Channel", "negative_labels": ["Cz"]},
        {"name": "O2", "positive": "O2", "negative_kind": "Mean", "negative_labels": ["A1"]},
    ]
    if not mixed:
        channels = ("Fz-AVG", "Cz-AVG", "O1-AVG", "M2-AVG")
        formulas = [dict(formulas[0], name=name, positive=name[:-4]) for name in channels]
    recording = SimpleNamespace(source_sha256="fixture-sha256", channels=channels)

    class FakeRecordings:
        storage_dir = None

        def require_recording(self, _recording_id):
            return recording

        def analysis_signal_provenance(self, _recording):
            return {"formulas": formulas, "analysis_reference": "average"}

    class FakePreprocessing:
        def prepare_continuous(self, *_args, **_kwargs):
            assert not mixed, "invalid groups must be rejected before preprocessing"
            return SimpleNamespace(
                sfreq=sfreq,
                data=rng.normal(0.0, 10e-6, (10 * int(sfreq), len(channels))),
                channel_names=channels,
            )

    monkeypatch.setattr(connectivity_service_module, "scientific_channel_names", lambda *_: channels)
    service = ConnectivityService(FakeRecordings(), FakePreprocessing())
    request = ConnectivityWindowRequest(start_s=0.0, window_s=10.0, band="alpha")
    if mixed:
        with pytest.raises(ConnectivityUnavailableError) as exc:
            service.compute_window("rec-1", request)
        assert exc.value.code == "NETWORK_REQUIRES_COMMON_REFERENCE"
        return
    response = service.compute_window("rec-1", request)
    assert response.channels == ["Fz-AVG", "Cz-AVG", "O1-AVG"]
    assert response.excluded_non_cortical_channels == ["M2-AVG"]
    assert response.provenance["channel_formula_status"] == "validated"
    assert response.provenance["quality_control"]["primitive_peak_amplitude_limit_uv"] is None
    assert response.provenance["preprocessing"]["artifact_rejection"]["policy"] == "none"
    assert response.provenance["filter_phase"] == "zero_phase"


def test_research_audit_rejects_only_selected_channels_in_complete_epochs():
    from scripts.validate_research_recording import static_rejection_expected

    baseline = dict(actual_start_s=1, sfreq_hz=250, epoch_count=2, epoch_s=2, channels=["F3", "F4"])

    def reject(start, end, channels):
        segment = dict(start_sample=start, end_sample=end, channels=channels)
        return static_rejection_expected(dict(segments=[segment]), baseline)

    assert reject(250, 251, ["f3"])
    assert reject(1249, 1250, [])
    assert not reject(249, 250, [])
    assert not reject(1250, 1300, [])
    assert not reject(250, 251, ["ECG"])


def test_connectivity_service_rejects_preprocessed_artifact_intervals(monkeypatch):
    sfreq = 200.0
    channels = ("F3", "F4")
    recording = SimpleNamespace(source_sha256="fixture-sha256")
    segment = SimpleNamespace(start_sample=100, end_sample=300, channels=("F3",))

    class FakeRecordings:
        storage_dir = None

        def require_recording(self, _recording_id):
            return recording

        def analysis_signal_provenance(self, _recording):
            return {"formulas": [], "analysis_reference": "original"}

    class FakePreprocessing:
        def prepare_continuous(self, *_args, **_kwargs):
            return SimpleNamespace(
                sfreq=sfreq,
                data=np.random.default_rng(3).normal(0.0, 10e-6, (10 * int(sfreq), len(channels))),
                channel_names=channels,
                artifact_intervals=(segment,),
            )

    monkeypatch.setattr(connectivity_service_module, "scientific_channel_names", lambda *_: channels)
    request = ConnectivityWindowRequest(
        start_s=0.0,
        window_s=10.0,
        band="alpha",
        preprocessing={"artifact_rejection": {
            "policy": "reject",
            "peak_to_peak_uv": 300.0,
            "muscle_zscore_threshold": None,
            "manual_segments": [],
        }},
    )
    with pytest.raises(ConnectivityUnavailableError) as exc:
        ConnectivityService(FakeRecordings(), FakePreprocessing()).compute_window("rec-1", request)
    assert exc.value.code == "REJECTED_ARTIFACT_INTERVAL"

    annotation_request = ConnectivityWindowRequest(
        start_s=0.0,
        window_s=10.0,
        band="alpha",
        preprocessing={"artifact_rejection": {
            "policy": "annotate",
            "peak_to_peak_uv": 300.0,
            "muscle_zscore_threshold": None,
            "manual_segments": [],
        }},
    )
    annotated = ConnectivityService(FakeRecordings(), FakePreprocessing()).compute_window(
        "rec-1", annotation_request
    )
    assert annotated.provenance["quality_control"]["artifact_policy"] == "annotate"
    assert annotated.provenance["quality_control"]["artifact_rejection_enabled"] is False


def test_metrics_match_independent_epoch_reference():
    sfreq = 200.0
    rng = np.random.default_rng(27)
    t = np.arange(30 * sfreq) / sfreq
    phase = np.repeat(np.array([0.25, 0.35, 0.45, 0.55, 0.65, 0.75]), int(5 * sfreq))
    data = np.column_stack((
        10e-6 * np.sin(2 * np.pi * 10 * t) + rng.normal(0, 0.2e-6, t.size),
        8e-6 * np.sin(2 * np.pi * 10 * t - phase) + rng.normal(0, 0.2e-6, t.size),
    ))
    epoch_samples = int(2.0 * sfreq)  # Alpha uses max(2 s, 5 / low-band-edge) epochs.
    epochs = data[: (data.shape[0] // epoch_samples) * epoch_samples].reshape(-1, epoch_samples, 2)
    epochs = epochs - epochs.mean(axis=1, keepdims=True)
    spectra = np.fft.rfft(epochs * np.hanning(epochs.shape[1])[None, :, None], axis=1)
    frequencies = np.fft.rfftfreq(epochs.shape[1], 1 / sfreq)
    expected = {}
    for metric in ("wpli", "coherence", "plv"):
        by_frequency = []
        for bin_index in np.flatnonzero((frequencies >= 8) & (frequencies < 13)):
            x, y = spectra[:, bin_index, 0], spectra[:, bin_index, 1]
            cross = x * y.conj()
            if metric == "wpli":
                imaginary = cross.imag
                numerator = imaginary.sum() ** 2 - np.square(imaginary).sum()
                denominator = np.abs(imaginary).sum() ** 2 - np.square(imaginary).sum()
                by_frequency.append(numerator / denominator if denominator > 0 else 0.0)
            elif metric == "coherence":
                by_frequency.append(
                    abs(cross.sum()) ** 2
                    / (np.square(abs(x)).sum() * np.square(abs(y)).sum())
                )
            else:
                phase_difference = (x / np.maximum(abs(x), 1e-30)) * (y / np.maximum(abs(y), 1e-30)).conj()
                by_frequency.append(abs(phase_difference.mean()))
        expected[metric] = float(np.clip(np.mean(by_frequency), 0.0, 1.0))

    for metric, reference in expected.items():
        result = compute_functional_connectivity(data, sfreq, ("F3", "F4"), metric=metric, band="alpha")
        assert result.matrix[0, 1] == pytest.approx(reference, abs=1e-12)
        if metric == "coherence":
            assert result.metric_label == "Magnitude-squared coherence（平方相干）"


def test_connectivity_band_boundary_is_owned_by_higher_band():
    frequencies = np.array([29.5, 30.0, 30.5])
    assert frequency_band_mask(frequencies, "beta").tolist() == [True, False, False]
    assert frequency_band_mask(frequencies, "gamma").tolist() == [False, True, True]


def test_phase_lagged_alpha_coupling_is_detected_across_all_metrics_and_hubs_rank_first():
    rng = np.random.default_rng(7)
    sfreq = 200.0
    t = np.arange(int(12 * sfreq), dtype=np.float64) / sfreq
    # Broadband alpha coupling (8.5..12.5 Hz) with quarter-cycle lag
    sig_o1 = sum(8e-6 * np.sin(2.0 * np.pi * f * t) for f in (8.5, 9.5, 10.5, 11.5, 12.5)) + 0.5e-6 * rng.standard_normal(t.size)
    sig_o2 = sum(8e-6 * np.sin(2.0 * np.pi * f * t - np.pi / 2.0) for f in (8.5, 9.5, 10.5, 11.5, 12.5)) + 0.5e-6 * rng.standard_normal(t.size)
    sig_fp1 = 3e-6 * rng.standard_normal(t.size)
    sig_fp2 = 3e-6 * rng.standard_normal(t.size)
    data_v = np.column_stack([sig_fp1, sig_fp2, sig_o1, sig_o2])
    channels = ("Fp1", "Fp2", "O1", "O2")

    for metric in ("wpli", "coherence", "plv"):
        alpha_res = compute_functional_connectivity(data_v, sfreq, channels, metric=metric, band="alpha")
        gamma_res = compute_functional_connectivity(data_v, sfreq, channels, metric=metric, band="gamma")

        assert alpha_res.matrix.shape == (4, 4)
        assert np.allclose(alpha_res.matrix, alpha_res.matrix.T)
        assert np.allclose(np.diag(alpha_res.matrix), 0.0)
        assert np.all((alpha_res.matrix >= 0.0) & (alpha_res.matrix <= 1.0))

        assert alpha_res.matrix[2, 3] > 0.90
        assert gamma_res.matrix[2, 3] < 0.55
        assert {h["channel"] for h in alpha_res.hubs[:2]} == {"O1", "O2"}
        assert alpha_res.edges[0]["weight"] == pytest.approx(alpha_res.max_strength)


def test_connectivity_rejects_short_windows_few_channels_and_non_finite_data():
    sfreq = 200.0
    short = np.zeros((int(1.5 * sfreq), 3), dtype=np.float64)
    with pytest.raises(ConnectivityUnavailableError) as exc_short:
        compute_functional_connectivity(short, sfreq, ("F3", "Fz", "F4"))
    assert exc_short.value.code == "INSUFFICIENT_WINDOW_DURATION"

    one_ch = np.zeros((int(6.0 * sfreq), 1), dtype=np.float64)
    with pytest.raises(ConnectivityUnavailableError) as exc_ch:
        compute_functional_connectivity(one_ch, sfreq, ("Cz",))
    assert exc_ch.value.code == "INSUFFICIENT_CORTICAL_CHANNELS"

    nan_data = np.full((int(10.0 * sfreq), 2), np.nan, dtype=np.float64)
    with pytest.raises(ConnectivityUnavailableError) as exc_nan:
        compute_functional_connectivity(nan_data, sfreq, ("F3", "F4"))
    assert exc_nan.value.code == "INSUFFICIENT_USABLE_CHANNELS"


def test_debiased_wpli_keeps_default_window_noise_near_zero():
    rng = np.random.default_rng(42)
    sfreq = 256
    weights = [
        compute_functional_connectivity(rng.normal(0, 10e-6, (30 * sfreq, 2)), sfreq, ("F3", "F4"))
        .matrix[0, 1]
        for _ in range(100)
    ]
    assert np.mean(weights) < 0.05
    assert np.count_nonzero(np.asarray(weights) >= 0.30) == 0


def test_amplitude_rejection_is_opt_in_and_reports_clean_epoch_count():
    sfreq = 200.0
    rng = np.random.default_rng(81)
    data = rng.normal(0.0, 10e-6, (int(10 * sfreq), 2))
    t = np.arange(int(2 * sfreq), dtype=np.float64) / sfreq
    data[: int(2 * sfreq), 0] += 500e-6 * np.sin(2.0 * np.pi * 10.0 * t)

    no_hidden_gate = compute_functional_connectivity(data, sfreq, ("F3", "F4"), band="alpha")
    assert no_hidden_gate.clean_epoch_count == 5

    with pytest.raises(ConnectivityUnavailableError) as exc:
        compute_functional_connectivity(
            data, sfreq, ("F3", "F4"), band="alpha", artifact_peak_uv=300.0
        )
    assert exc.value.code == "INSUFFICIENT_CLEAN_EPOCHS"


def test_delta_requires_five_nonoverlapping_five_second_epochs():
    sfreq = 200
    rng = np.random.default_rng(2)
    signal = rng.normal(0, 10e-6, (30 * sfreq, 2))
    with pytest.raises(ConnectivityUnavailableError, match="25 秒"):
        compute_functional_connectivity(signal[:20 * sfreq], sfreq, ("F3", "F4"), band="delta")
    result = compute_functional_connectivity(signal, sfreq, ("F3", "F4"), band="delta")
    assert (result.epoch_s, result.clean_epoch_count) == (5, 6)
    signal[::5 * sfreq] = np.nan
    with pytest.raises(ConnectivityUnavailableError) as exc:
        compute_functional_connectivity(signal, sfreq, ("F3", "F4"), band="delta")
    assert exc.value.code == "INSUFFICIENT_CLEAN_EPOCHS"


def test_flat_channel_is_excluded_and_zero_strength_has_no_partner():
    sfreq = 200
    t = np.arange(10 * sfreq) / sfreq
    x = 10e-6 * np.sin(2 * np.pi * 10 * t)
    result = compute_functional_connectivity(np.column_stack((x, 0.5 * x, np.zeros_like(x))), sfreq, ("F3", "F4", "Cz"))
    assert result.channels == ("F3", "F4")
    assert result.excluded_unusable_channels == ("Cz",)
    assert np.count_nonzero(result.matrix) == 0
    assert all(h["strongest_partner"] is None and h["strongest_weight"] is None for h in result.hubs)


def test_connectivity_http_endpoint_computes_real_window_and_excludes_reference_sites(tmp_path: Path):
    sfreq = 200.0
    t = np.arange(int(12 * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(11)
    o1 = sum(8e-6 * np.sin(2.0 * np.pi * f * t) for f in (8.5, 9.5, 10.5, 11.5, 12.5)) + 0.5e-6 * rng.standard_normal(t.size)
    o2 = sum(8e-6 * np.sin(2.0 * np.pi * f * t - np.pi / 2.0) for f in (8.5, 9.5, 10.5, 11.5, 12.5)) + 0.5e-6 * rng.standard_normal(t.size)
    fz = 4e-6 * rng.standard_normal(t.size)
    a1 = 2e-6 * rng.standard_normal(t.size)
    data_v = np.column_stack([fz, o1, o2, a1])
    raw_bytes = _write_edf(tmp_path / "conn_test.edf", data_v, ("Fz", "O1", "O2", "A1"), sfreq)

    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    recording = recordings.create_imported_recording("conn_test.edf", ".edf", raw_bytes)
    offline_prep = OfflineScientificPreprocessingService.for_recordings(recordings)

    app = FastAPI()
    app.state.connectivity_service = ConnectivityService(recordings, offline_prep)
    app.include_router(connectivity_router)

    with TestClient(app) as client:
        ok_resp = client.post(
            f"/api/recordings/{recording.id}/connectivity/window",
            json={"start_s": 1.0, "window_s": 11.0, "metric": "wpli", "band": "alpha"},
        )
        missing_resp = client.post(
            "/api/recordings/missing-recording-id/connectivity/window",
            json={"start_s": 0.0, "window_s": 10.0, "metric": "wpli", "band": "alpha"},
        )

    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["recording_id"] == recording.id
    assert body["metric"] == "wpli"
    assert body["band"] == "alpha"
    assert body["channels"] == ["Fz", "O1", "O2"]
    assert body["excluded_non_cortical_channels"] == ["A1"]
    assert len(body["matrix"]) == 3
    assert body["edges"][0]["weight"] > 0.85
    assert {body["edges"][0]["source"], body["edges"][0]["target"]} == {"O1", "O2"}
    assert body["provenance"]["filter_hz"] == [1.0, 50.0]
    assert body["requested_window_s"] == 11.0
    assert body["actual_start_s"] == 1.0
    assert body["actual_end_s"] == 11.0
    evidence = body["provenance"]["effective_evidence"]
    assert evidence["requested_end_s"] == 12.0
    assert (evidence["sample_start"], evidence["sample_end"]) == (200, 2200)
    assert body["provenance"]["channel_formula_status"] == "unavailable"

    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "RECORDING_NOT_FOUND"


def test_ambiguous_formula_preserves_spectral_row_but_cannot_create_a_site_or_edge():
    from app.services.analysis.cortical_inputs import select_cortical_channels

    names = ("O2", "F3", "O1", "ECG")
    formulas = [{"name": name, "positive": name, "negative_kind": "originalhardwarereference"}
                for name in names[:3]]
    formulas.append({**formulas[1], "name": " f3 "})
    inputs = (names, {"o1", "o2", "f3"}, {"formulas": formulas}, ["ECG"])
    edges = select_cortical_channels(*inputs, require_single=True, check_cancelled=lambda: None)
    rows = select_cortical_channels(*inputs, require_single=False, check_cancelled=lambda: None)
    assert edges.indices == [0, 2] and edges.channels == ["O2", "O1"]
    assert edges.excluded == ["ECG", "F3"]
    assert rows.channels == ["O2", "F3", "O1"]
    assert rows.labels == edges.labels == {"O2": "O2", "O1": "O1"}
