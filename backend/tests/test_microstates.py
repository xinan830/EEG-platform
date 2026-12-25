"""Unit and HTTP contract tests for EEG microstate analysis."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyedflib
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.microstates import router as microstates_router
from app.models.microstates import MicrostatesAnalyzeRequest
from app.scientific.primitives.microstates import (
    MicrostatesUnavailableError,
    compute_microstates,
)
from app.scientific.primitives.microstates_templates import (
    build_synthetic_test_maps,
    order_data_driven_microstates,
)
from app.services.analysis.microstates_service import MicrostatesService
from app.services.analysis.microstates_reference import (
    microstates_reference_identity,
    microstates_reference_profile_id,
    resolve_configured_microstates_reference,
    resolve_microstates_reference,
    resolve_selected_microstates_reference,
)
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.models.recording import RecordingSummary
from app.services.recordings.recordings import RecordingService

CHANNELS_19 = (
    "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8",
    "T7", "C3", "Cz", "C4", "T8",
    "P7", "P3", "Pz", "P4", "P8",
    "O1", "O2",
)

COORDS_19 = np.array([
    [-0.31, -0.88], [0.31, -0.88],
    [-0.74, -0.52], [-0.42, -0.48], [0.00, -0.45], [0.42, -0.48], [0.74, -0.52],
    [-0.90, 0.00], [-0.46, 0.00], [0.00, 0.00], [0.46, 0.00], [0.90, 0.00],
    [-0.74, 0.52], [-0.42, 0.48], [0.00, 0.45], [0.42, 0.48], [0.74, 0.52],
    [-0.31, 0.88], [0.31, 0.88],
], dtype=np.float64)


def _synthesize_microstate_eeg(
    *,
    sfreq: float = 200.0,
    duration_s: float = 24.0,
    sequence: tuple[int, ...] = (0, 2, 3, 1),
    block_ms: float = 120.0,
    noise_uv: float = 0.4,
    seed: int = 7,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n_samples = int(round(duration_s * sfreq))
    templates = build_synthetic_test_maps(COORDS_19)  # (4, 19), test fixture only
    t = np.arange(n_samples, dtype=np.float64) / sfreq
    block_samples = max(4, int(round(block_ms * sfreq / 1000.0)))

    data_uv = np.zeros((n_samples, len(CHANNELS_19)), dtype=np.float64)
    carrier = 25.0 * np.sin(2.0 * np.pi * 10.0 * t)
    for start in range(0, n_samples, block_samples):
        stop = min(n_samples, start + block_samples)
        state = sequence[(start // block_samples) % len(sequence)]
        data_uv[start:stop] = carrier[start:stop, None] * templates[state][None, :]
    data_uv += noise_uv * rng.standard_normal(data_uv.shape)
    return data_uv * 1e-6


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


def test_data_driven_ids_follow_full_gev_order_and_fix_map_polarity():
    centers = np.array([
        [1.0, -1.0, 0.0, 0.0],
        [-1.0, 0.0, 1.0, 0.0],
        [0.0, 1.0, 0.0, -1.0],
        [0.0, 0.0, -1.0, 1.0],
    ])
    order, invert, labels, titles, _ = order_data_driven_microstates(
        centers,
        np.zeros((4, 2)),
        np.array([0.1, 0.4, 0.2, 0.3]),
    )

    assert order == [1, 3, 2, 0]
    assert labels == ["MS1", "MS2", "MS3", "MS4"]
    assert all(title.startswith("数据驱动状态") for title in titles)
    assert invert[0] is True
    assert invert[1] is True


def test_synthetic_data_driven_alignment_gev_and_transitions():
    data_v = _synthesize_microstate_eeg()
    res = compute_microstates(data_v, 200.0, CHANNELS_19, COORDS_19, n_clusters=4, bandpass="2-20")

    assert [c.label for c in res.classes] == ["MS1", "MS2", "MS3", "MS4"]
    assert res.global_gev > 0.75
    labeled = [seg for seg in res.segments if seg.state >= 0]
    duration = sum(seg.end_ms - seg.start_ms for seg in labeled)
    for cls in res.classes:
        runs = [seg.end_ms - seg.start_ms for seg in labeled if seg.state == cls.index]
        assert cls.coverage_ratio == pytest.approx(sum(runs) / duration)
        assert cls.mean_duration_ms == pytest.approx(np.mean(runs))
        assert cls.occurrence_hz == pytest.approx(len(runs) * 1000 / duration)
    assert sum(c.coverage_ratio for c in res.classes) == pytest.approx(1.0, abs=0.05)

    assert all(cls.title.startswith("数据驱动状态") for cls in res.classes)
    # A fitted map is L2-normalized and restored from GFP.  Therefore every
    # returned topography has the same channel-wise standard deviation; this
    # catches the missing sqrt(N) amplitude factor without assuming a
    # literature template identity.
    map_stds = [float(np.std(cls.channel_values_uv)) for cls in res.classes]
    assert min(map_stds) > 0.0
    assert all(value == pytest.approx(res.mean_peak_gfp_uv, rel=1e-6) for value in map_stds)

    mat = np.asarray(res.transition_matrix)
    assert np.allclose(np.diag(mat), 0.0)
    assert np.allclose(mat.sum(axis=1), 1.0, atol=1e-4)
    # State IDs are data-driven, so resolve the synthetic map identities from
    # the generated topographies before checking the known cycle.
    templates = build_synthetic_test_maps(COORDS_19)
    state_for_template: dict[int, int] = {}
    for state_idx, cls in enumerate(res.classes):
        vec = np.asarray(cls.channel_values_uv, dtype=np.float64)
        vec = (vec - vec.mean()) / np.linalg.norm(vec - vec.mean())
        template_idx = int(np.argmax(np.abs(templates @ vec)))
        state_for_template[template_idx] = state_idx
    synthetic_cycle = (0, 2, 3, 1, 0)
    for source, target in zip(synthetic_cycle[:-1], synthetic_cycle[1:], strict=True):
        assert mat[state_for_template[source], state_for_template[target]] > 0.5
    assert res.shannon_entropy_bits >= 0.0
    assert "→" in res.dominant_sequence


def test_k5_and_car_invariance_and_bad_segment_mask():
    data_v = _synthesize_microstate_eeg()
    res5 = compute_microstates(data_v, 200.0, CHANNELS_19, COORDS_19, n_clusters=5)
    assert [c.label for c in res5.classes] == ["MS1", "MS2", "MS3", "MS4", "MS5"]

    # Adding common-mode offset across all channels must leave CAR microstates unchanged.
    t = np.arange(data_v.shape[0], dtype=np.float64) / 200.0
    common = (40e-6 * np.sin(2.0 * np.pi * 6.0 * t))[:, None]
    res_baseline = compute_microstates(data_v, 200.0, CHANNELS_19, COORDS_19, n_clusters=4)
    res_shifted = compute_microstates(data_v + common, 200.0, CHANNELS_19, COORDS_19, n_clusters=4)
    assert res_shifted.global_gev == pytest.approx(res_baseline.global_gev, abs=1e-4)

    # Inject huge 5000 uV spike inside masked bad interval; must not corrupt templates.
    corrupted = data_v.copy()
    corrupted[1000:1400, 0] = 5000e-6
    corrupted[1000:1400, 5] = -5000e-6
    res_bad = compute_microstates(
        corrupted, 200.0, CHANNELS_19, COORDS_19, n_clusters=4, bad_intervals_samples=((1000, 1400),)
    )
    assert res_bad.global_gev > 0.70
    assert any(seg.state == -1 for seg in res_bad.segments)


def test_reference_resolution_prefers_uniform_configured_average_and_rejects_mixed():
    formulas = [
        {"negative_kind": "mean", "negative_labels": ["F3", "F4", "Cz"]},
        {"negative_kind": "mean", "negative_labels": ["Cz", "F4", "F3"]},
    ]
    apply_car, labels, source = resolve_microstates_reference(formulas)
    assert not apply_car
    assert labels == ("F3", "F4", "Cz")
    assert source == "recording_montage_snapshot"

    apply_car, labels, source = resolve_microstates_reference(
        formulas, excluded_bad_channels=["F4"]
    )
    assert not apply_car
    assert labels == ("F3", "Cz")
    assert source == "recording_montage_snapshot"

    apply_car, labels, source = resolve_microstates_reference(
        [{"negative_kind": "originalhardwarereference", "negative_labels": []}]
    )
    assert apply_car
    assert labels == ()
    assert source == "microstates_algorithm_fallback"

    with pytest.raises(MicrostatesUnavailableError) as exc_info:
        resolve_microstates_reference(
            [formulas[0], {"negative_kind": "originalhardwarereference", "negative_labels": []}],
        )
    assert exc_info.value.code == "INCONSISTENT_REFERENCE_SCHEME"


def test_selected_reference_validation_preserves_ref_and_rejects_mixed_bipolar():
    apply_car, labels, source, mode = resolve_selected_microstates_reference([
        {"negative_kind": "originalhardwarereference", "negative_labels": []},
        {"negative_kind": "originalhardwarereference", "negative_labels": []},
    ])
    assert not apply_car
    assert labels == ()
    assert source == "selected_montage_snapshot"
    assert mode == "original_hardware_reference"

    apply_car, labels, source, mode = resolve_selected_microstates_reference([
        {"negative_kind": "mean", "negative_labels": ["M1", "M2"]},
        {"negative_kind": "mean", "negative_labels": ["M1", "M2"]},
    ])
    assert not apply_car
    assert labels == ("M1", "M2")
    assert mode == "mean_reference"

    with pytest.raises(MicrostatesUnavailableError) as exc_info:
        resolve_selected_microstates_reference([
            {"negative_kind": "channel", "negative_labels": ["M1"]},
            {"negative_kind": "channel", "negative_labels": ["M2"]},
        ])
    assert exc_info.value.code == "MICROSTATES_REQUIRES_COMMON_REFERENCE"


def _reference_profile(profile_id, labels, *, default=False, kind="mean"):
    labels = list(labels)
    return {
        "id": profile_id,
        "average_reference_labels": labels,
        "is_acquisition_default": default,
        "formulas": [{
            "negative_kind": kind,
            "negative_labels": labels if kind == "mean" else labels[:2],
        }],
    }


def test_configured_reference_uses_selected_or_default_profile_and_rejects_invalid_group():
    catalogue = (
        _reference_profile("ref", [], default=False, kind="originalhardwarereference"),
        _reference_profile("car", ["F3", "F4"], default=True),
    )
    assert resolve_configured_microstates_reference(
        {}, catalogue, montage_id="car",
    ) == ("F3", "F4")
    assert resolve_configured_microstates_reference({}, catalogue) == ("F3", "F4")
    assert resolve_configured_microstates_reference(
        {}, ({"id": "ref", "average_reference_labels": []},),
    ) is None

    with pytest.raises(MicrostatesUnavailableError) as bad_channel:
        resolve_configured_microstates_reference(
            {}, catalogue, available_channels=("F3",), montage_id="car",
        )
    assert bad_channel.value.code == "INVALID_CONFIGURED_AVERAGE_REFERENCE"

    with pytest.raises(MicrostatesUnavailableError) as duplicate:
        resolve_configured_microstates_reference(
        {}, ({**_reference_profile("car", ["F3", "f3"]), "formulas": [
            {"negative_kind": "mean", "negative_labels": ["F3", "f3"]},
        ]},),
            montage_id="car",
        )
    assert duplicate.value.code == "INVALID_CONFIGURED_AVERAGE_REFERENCE"


def test_configured_reference_finds_selected_or_unique_average_group():
    catalogue = (
        _reference_profile("ref", [], default=True, kind="originalhardwarereference"),
        {**_reference_profile("average", ["F3", "F4"]), "source_profile_id": "pop-average"},
    )
    assert resolve_configured_microstates_reference(
        {}, catalogue, montage_id="average",
    ) == ("F3", "F4")
    assert microstates_reference_profile_id(catalogue, ("F3", "F4"), "average") == "pop-average"
    duplicate_snapshot = {
        **_reference_profile("analysis-copy", ["F3", "F4"]),
        "source_profile_id": "pop-average",
    }
    assert microstates_reference_profile_id(
        (*catalogue, duplicate_snapshot), ("F3", "F4"), "system-ant-ref",
    ) == "pop-average"
    # When there is no selected average profile, the one unambiguous average
    # group in the verified recording catalogue is still used.
    assert resolve_configured_microstates_reference({}, catalogue) == ("F3", "F4")

    ambiguous = (
        *catalogue,
        _reference_profile("other-average", ["C3", "C4"]),
    )
    with pytest.raises(MicrostatesUnavailableError) as exc_info:
        resolve_configured_microstates_reference({}, ambiguous)
    assert exc_info.value.code == "AMBIGUOUS_CONFIGURED_AVERAGE_REFERENCE"


def test_reference_identity_changes_when_configured_average_group_changes():
    first = microstates_reference_identity(
        "car", ({**_reference_profile("car", ["F3", "F4"]), "fingerprint": "a"},),
        ("F3", "F4"),
    )
    second = microstates_reference_identity(
        "car", ({**_reference_profile("car", ["F3", "Cz"]), "fingerprint": "b"},),
        ("F3", "Cz"),
    )
    assert first != second


def test_service_uses_selected_ref_montage_for_preprocessing_and_microstates(monkeypatch):
    projected_names = tuple(f"{name}-REF" for name in CHANNELS_19)
    display_profile = {
        "id": "display-ref",
        "fingerprint": "snapshot-digest",
        "average_reference_labels": [],
        "is_acquisition_default": False,
        "formulas": [{"negative_kind": "originalhardwarereference", "negative_labels": []}],
    }
    recording = RecordingSummary(
        id="recording",
        original_name="recording.wpf",
        stored_name="wpf-montage:C:/recording",
        extension=".wpf",
        created_at="2026-12-12T00:00:00Z",
        sfreq=200.0,
        duration_s=24.0,
        channels=projected_names,
        raw_channel_labels=CHANNELS_19,
        selected_montage_id="display-ref",
        montage_catalogue=(display_profile,),
    )
    positions = {
        name: {"x": float(x), "y": float(y), "status": "available"}
        for name, (x, y) in zip(CHANNELS_19, COORDS_19, strict=True)
    }

    class FakeRecordings:
        storage_dir = None

        def require_recording(self, _recording_id):
            return recording

        def select_analysis_montage(self, item, _montage_id):
            return replace(item, channels=projected_names, selected_montage_id="display-ref")

        def analysis_signal_provenance(self, _recording):
            return {
                "average_reference_labels": [],
                "map_positions": positions,
                "formulas": [
                    {"name": f"{name}-REF", "positive": name, "negative_kind": "originalhardwarereference", "negative_labels": []}
                    for name in CHANNELS_19
                ],
            }

    prepared = SimpleNamespace(
        data=_synthesize_microstate_eeg(),
        sfreq=200.0,
        channel_names=projected_names,
        source_identity="physical-source",
        artifact_intervals=(),
    )
    calls = {}

    class FakePreprocessing:
        def prepare_continuous(self, target, **kwargs):
            calls["stored_name"] = target.stored_name
            calls["channels"] = target.channels
            calls["raw_unprojected"] = kwargs["raw_unprojected"]
            return prepared

    import app.services.analysis.microstates_service as service_module

    monkeypatch.setattr(
        service_module, "scientific_channel_names", lambda _recordings, item: item.channels,
    )
    original_compute = service_module.compute_microstates
    captured = {}

    def capture_compute(data, *args, **kwargs):
        captured["data"] = data.copy()
        return original_compute(data, *args, **kwargs)

    monkeypatch.setattr(service_module, "compute_microstates", capture_compute)
    service = MicrostatesService(FakeRecordings(), FakePreprocessing())
    response = service.analyze(
        "recording",
        MicrostatesAnalyzeRequest(start_s=0, window_s=24, montage_id="display-ref"),
    )

    assert calls["stored_name"] == "wpf-montage:C:/recording"
    assert calls["channels"] == projected_names
    assert calls["raw_unprojected"] is False
    assert response.provenance["reference_channels"] == []
    assert response.provenance["reference_source"] == "selected_montage_snapshot"
    assert response.provenance["reference_mode"] == "original_hardware_reference"
    assert response.provenance["analysis_montage_id"] == "display-ref"
    assert response.provenance["preprocessing_montage_id"] == "display-ref"
    assert response.provenance["microstates_montage_id"] == "display-ref"
    assert response.provenance["display_montage_id"] == "display-ref"
    assert response.provenance["display_montage_unchanged"] is True
    assert np.array_equal(captured["data"], prepared.data)


    # These requests round to the same four decimals but straddle sample 1 at 200 Hz.
    for start_s, first_row in ((0.00499, 0), (0.00501, 1)):
        service.analyze("recording", MicrostatesAnalyzeRequest(
            start_s=start_s, window_s=23, montage_id="display-ref",
        ))
        np.testing.assert_array_equal(captured["data"][0], prepared.data[first_row])


def test_service_uses_selected_average_montage_without_second_car(monkeypatch):
    projected_names = tuple(f"{name}-AVG" for name in CHANNELS_19)
    average_profile = {
        "id": "display-average",
        "fingerprint": "average-snapshot-digest",
        "average_reference_labels": list(CHANNELS_19),
        "is_acquisition_default": False,
        "formulas": [{"negative_kind": "mean", "negative_labels": list(CHANNELS_19)}],
    }
    recording = RecordingSummary(
        id="average-recording", original_name="recording.wpf", stored_name="wpf-montage:C:/recording",
        extension=".wpf", created_at="2026-12-12T00:00:00Z", sfreq=200.0, duration_s=24.0,
        channels=projected_names, raw_channel_labels=CHANNELS_19, selected_montage_id="display-average",
        montage_catalogue=(average_profile,),
    )
    positions = {
        name: {"x": float(x), "y": float(y), "status": "available"}
        for name, (x, y) in zip(CHANNELS_19, COORDS_19, strict=True)
    }

    class FakeRecordings:
        storage_dir = None

        def require_recording(self, _recording_id):
            return recording

        def select_analysis_montage(self, item, _montage_id):
            return replace(item, channels=projected_names, selected_montage_id="display-average")

        def analysis_signal_provenance(self, _recording):
            return {
                "average_reference_labels": list(CHANNELS_19), "map_positions": positions,
                "formulas": [
                    {"name": f"{name}-AVG", "positive": name, "negative_kind": "mean", "negative_labels": list(CHANNELS_19)}
                    for name in CHANNELS_19
                ],
            }

    prepared = SimpleNamespace(
        data=_synthesize_microstate_eeg(), sfreq=200.0, channel_names=projected_names,
        source_identity="average-source", artifact_intervals=(),
    )
    calls = {}

    class FakePreprocessing:
        def prepare_continuous(self, target, **kwargs):
            calls["target"] = target
            calls["raw_unprojected"] = kwargs["raw_unprojected"]
            return prepared

    import app.services.analysis.microstates_service as service_module
    monkeypatch.setattr(
        service_module, "scientific_channel_names", lambda _recordings, item: item.channels,
    )
    captured = {}
    original_compute = service_module.compute_microstates

    def capture_compute(data, *args, **kwargs):
        captured["data"] = data.copy()
        captured["apply_average_reference"] = kwargs["apply_average_reference"]
        return original_compute(data, *args, **kwargs)

    monkeypatch.setattr(service_module, "compute_microstates", capture_compute)
    response = MicrostatesService(FakeRecordings(), FakePreprocessing()).analyze(
        "average-recording", MicrostatesAnalyzeRequest(start_s=0, window_s=24),
    )

    assert calls["target"].selected_montage_id == "display-average"
    assert calls["raw_unprojected"] is False
    assert captured["apply_average_reference"] is False
    assert np.array_equal(captured["data"], prepared.data)
    assert response.provenance["reference_mode"] == "mean_reference"
    assert response.provenance["reference_source"] == "selected_montage_snapshot"


def test_m1_m2_pair_is_not_mistaken_for_configured_car():
    catalogue = (
        _reference_profile("system-ant-ref", [], default=True, kind="originalhardwarereference"),
        _reference_profile("system-ant-average", ["F3", "F4", "Cz"]),
        _reference_profile("system-ant-m1-m2", ["M1", "M2"], kind="specifiedpair"),
    )

    assert resolve_configured_microstates_reference({}, catalogue) == ("F3", "F4", "Cz")
    assert microstates_reference_profile_id(catalogue, ("F3", "F4", "Cz"), "system-ant-ref") == "system-ant-average"


def test_channel_count_gates_and_low_density_warning():
    data_v = _synthesize_microstate_eeg()
    with pytest.raises(MicrostatesUnavailableError) as exc_info:
        compute_microstates(data_v[:, :7], 200.0, CHANNELS_19[:7], COORDS_19[:7], n_clusters=4)
    assert exc_info.value.code == "INSUFFICIENT_CORTICAL_CHANNELS"

    res_13 = compute_microstates(data_v[:, :13], 200.0, CHANNELS_19[:13], COORDS_19[:13], n_clusters=4)
    assert len(res_13.classes) == 4
    assert any("13" in w for w in res_13.warnings)


def test_microstates_http_endpoint_roundtrip(tmp_path: Path):
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    edf_data = np.column_stack([_synthesize_microstate_eeg(), np.zeros(4800, dtype=np.float64)])
    edf_bytes = _write_edf(tmp_path / "ms_test.edf", edf_data, (*CHANNELS_19, "A1"), 200.0)
    summary = recordings.create_imported_recording("ms_test.edf", ".edf", edf_bytes)
    prep_service = OfflineScientificPreprocessingService.for_recordings(recordings)
    service = MicrostatesService(recordings, prep_service)

    app = FastAPI()
    app.include_router(microstates_router)
    app.state.microstates_service = service
    app.state.recording_service = recordings
    app.state.offline_scientific_preprocessing_service = prep_service
    app.state.audit_service = SimpleNamespace(record=lambda *args, **kwargs: None)
    client = TestClient(app)

    resp = client.post(
        f"/api/recordings/{summary.id}/microstates/analyze",
        json={"start_s": 0.0, "window_s": 24.0, "n_clusters": 4, "bandpass": "2-20"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["classes"]) == 4
    assert body["classes"][0]["grid_width"] == 65
    assert body["classes"][0]["grid_height"] == 65
    assert len(body["segments"]) > 0
    assert len(body["gfp_uv"]) > 100
    assert "A1" in body["excluded_non_cortical_channels"]
    assert any("科学预处理" in w for w in body["warnings"])
    assert body["provenance"]["label_semantics"] == "data_driven_state_ids"
    assert body["provenance"]["smoothing_factor"] == 10
    assert body["provenance"]["smoothing_window_ms"] == pytest.approx(20.0)
    assert body["provenance"]["mean_peak_gfp_uv"] > 0.0
    assert body["provenance"]["rereference"] == "algorithm_average_reference_cortical"

    resp_404 = client.post("/api/recordings/missing-id/microstates/analyze", json={"n_clusters": 4})
    assert resp_404.status_code == 404

    resp_422 = client.post(f"/api/recordings/{summary.id}/microstates/analyze", json={"n_clusters": 9})
    assert resp_422.status_code == 422
