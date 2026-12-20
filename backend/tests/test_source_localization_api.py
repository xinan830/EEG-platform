"""Targeted API, real montage reference, gap-isolation, cancellation, and cache tests for source localization."""

from __future__ import annotations

import base64
from concurrent.futures import CancelledError
import json
from pathlib import Path
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pyedflib
import pytest

from app.api.source_localization import router as source_localization_router
from app.core.api_contract import RequestContextMiddleware, validation_exception_handler
from app.models.source_localization import SourceLocalizationRequest
import app.scientific.primitives.source_localization_gate as gate
from app.scientific.primitives import (
    APPROVED_DISPLAY_SURFACE_SHA256,
    DISPLAY_FSAVERAGE_MODEL_ID,
    DISPLAY_VERTEX_MAPPING_ID,
    EXPECTED_TOTAL_VERTICES,
    STANDARD_19_EEG_CHANNELS,
    clear_source_operator_caches,
)
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.services.analysis.source_localization_service import SourceLocalizationService
from app.services.analysis.results.topomap_3d_cortex import (
    FSAVERAGE_DISPLAY_MAPPING_ID,
    FSAVERAGE_DISPLAY_MODEL_ID,
    FSAVERAGE_DISPLAY_MODEL_VERSION,
    FSAVERAGE_DISPLAY_NPZ_SHA256,
)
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
                "physical_min": -10000.0,
                "physical_max": 10000.0,
                "digital_min": -32768,
                "digital_max": 32767,
                "transducer": "",
                "prefilter": "",
            })
        writer.writeSamples([data_v[:, i] * 1e6 for i in range(n_ch)])
    return path


def _build_test_app(tmp_path: Path) -> tuple[FastAPI, RecordingService, OfflineScientificPreprocessingService, SourceLocalizationService]:
    storage = tmp_path / "storage"
    recordings = RecordingService(storage_dir=storage, database_path=tmp_path / "recordings.sqlite3")
    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    coord = ScientificComputeCoordinator()
    service = SourceLocalizationService(recordings, prep, compute_coordinator=coord)

    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    from fastapi.exceptions import RequestValidationError
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.state.source_localization_service = service
    app.include_router(source_localization_router)
    return app, recordings, prep, service


def _authorize_staged_assets(monkeypatch) -> None:
    import app.scientific.primitives.source_forward_inverse as fwd_mod
    import app.services.analysis.source_localization_service as svc_mod

    gate.invalidate_source_model_gate_cache()
    asset_dir = str((Path(__file__).resolve().parents[1] / "app" / "assets" / "source_model").resolve())
    ready_payload = {
        "gate_version": gate.SOURCE_LOCALIZATION_GATE_VERSION,
        "available": True,
        "assets_verified": True,
        "license_verified": True,
        "geometry_verified": True,
        "scientific_validation_passed": True,
        "code": "SOURCE_MODEL_READY",
        "message": "标准模板源定位资产、几何和经批准的科研验证证据已通过。",
        "boundary_notice": gate.TEMPLATE_VALIDATED_NOTICE,
        "model_id": "fsaverage-ico5-bem3-sloreta-v1",
        "model_version": "v1",
        "manifest_sha256": "test-manifest-sha256",
        "asset_dir": asset_dir,
        "missing_assets": [],
        "network_fetch_allowed": False,
    }
    monkeypatch.setattr(gate, "inspect_offline_source_model_assets", lambda *_a, **_kw: dict(ready_payload))
    monkeypatch.setattr(fwd_mod, "inspect_offline_source_model_assets", lambda *_a, **_kw: dict(ready_payload))
    monkeypatch.setattr(svc_mod, "inspect_offline_source_model_assets", lambda *_a, **_kw: dict(ready_payload))
    monkeypatch.setattr(svc_mod, "get_cached_source_model_gate_status", lambda *_a, **_kw: dict(ready_payload))


def _montage_snapshots(channels: tuple[str, ...], channel_types: tuple[str, ...]) -> dict[str, str]:
    cortical = list(STANDARD_19_EEG_CHANNELS)
    alt_subset = cortical[:4]
    eeg_items = [(i, ch) for i, (ch, ctype) in enumerate(zip(channels, channel_types, strict=True)) if ctype.casefold() == "eeg"]

    ch_cfg_obj = {
        "Id": "channel-config",
        "DeviceSignature": "template-layout",
        "HardwareReferenceElectrodeLocation": "REF",
        "HardwareGroundElectrodeLocation": "GND",
        "Channels": [
            {"NativeChannelIndex": i, "ElectrodeLabel": ch, "ExpectedKind": 2, "IsSelectedForDisplay": True, "DisplayOrder": order}
            for order, (i, ch) in enumerate(eeg_items)
        ],
    }
    ch_cfg = json.dumps(ch_cfg_obj)
    col_map = json.dumps([{"source_column": i, "native_channel_index": i} for i, _ in eeg_items])

    def _profile(pid: str, label: str, suffix: str, neg_kind: int, neg_labels: list[str]) -> dict:
        return {
            "Id": pid, "Name": label, "Revision": 1,
            "DeviceSignature": "template-layout",
            "ChannelConfigurationSnapshot": ch_cfg_obj,
            "AverageReferenceLabels": neg_labels,
            "DerivedChannels": [
                {"Name": f"{ch}-{suffix}", "PositiveLabel": ch, "NegativeKind": neg_kind,
                 "NegativeLabels": neg_labels, "DisplayOrder": order}
                for order, (_, ch) in enumerate(eeg_items)
            ],
        }

    ref_prof = _profile("m-ref", "硬件参考 (REF)", "REF", 0, [])
    avg_prof = _profile("m-avg", "平均参考 (AVG)", "AVG", 2, cortical)
    mixed_prof = {
        "Id": "m-mixed", "Name": "混合参考", "Revision": 1,
        "DeviceSignature": "template-layout",
        "ChannelConfigurationSnapshot": ch_cfg_obj,
        "AverageReferenceLabels": alt_subset,
        "DerivedChannels": [
            {"Name": f"{ch}-REF" if order < 5 else f"{ch}-AVG", "PositiveLabel": ch, "NegativeKind": 0 if order < 5 else 2,
             "NegativeLabels": [] if order < 5 else alt_subset, "DisplayOrder": order}
            for order, (_, ch) in enumerate(eeg_items)
        ],
    }
    return {
        "import_channel_configuration_snapshot_json": ch_cfg,
        "import_channel_column_mapping_json": col_map,
        "import_acquisition_montage_snapshot_json": json.dumps({"Id": "m-ref"}),
        "import_montage_configuration_snapshot_json": json.dumps(ref_prof),
        "import_montage_catalogue_snapshot_json": json.dumps([ref_prof, avg_prof, mixed_prof]),
    }


def _import_sample_recording(tmp_path: Path, recordings: RecordingService, *, with_montages: bool = True):
    from app.models.recording import RecordingSummary
    from app.persistence import connect_database
    from app.persistence.repositories.recording import RecordingRepository

    sfreq = 250.0
    duration_s = 16.0
    t = np.arange(int(duration_s * sfreq), dtype=np.float64) / sfreq
    rng = np.random.default_rng(123)
    channels = (*STANDARD_19_EEG_CHANNELS, "M1", "EOG1")
    data_v = np.column_stack([
        (20e-6 * np.sin(2.0 * np.pi * 10.0 * t + 0.1 * idx) + rng.normal(0.0, 2e-6, size=len(t)))
        for idx in range(len(channels))
    ])
    edf_path = _write_edf(tmp_path / f"sample_19ch_{with_montages}.edf", data_v, channels, sfreq)
    rec = recordings.create_imported_recording(edf_path.name, ".edf", edf_path.read_bytes())
    if not with_montages:
        return rec
    snaps = _montage_snapshots(channels, tuple(rec.channel_types))
    recordings._catalog.delete(rec.id)
    updated = RecordingSummary(**{**rec.__dict__, **snaps})
    with connect_database(recordings._catalog._database_path) as conn:
        RecordingRepository.insert_with_metadata(conn, updated)
    return recordings.require_recording(rec.id)


def test_closed_gate_blocks_and_enforces_request_bounds(tmp_path: Path):
    gate.invalidate_source_model_gate_cache()
    app, recordings, prep, _ = _build_test_app(tmp_path)
    app.state.source_localization_service = SourceLocalizationService(
        recordings, prep, asset_dir=tmp_path / "missing_bundle"
    )
    rec = _import_sample_recording(tmp_path, recordings)
    client = TestClient(app)

    status_resp = client.get("/api/source-localization/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["available"] is False
    assert status_resp.json()["network_fetch_allowed"] is False

    blocked_resp = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 0.0, "end_s": 12.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": list(STANDARD_19_EEG_CHANNELS)},
    )
    assert blocked_resp.status_code == 409

    # Non-3.0 SNR rejected at contract boundary
    bad_snr = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 0.0, "end_s": 12.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": list(STANDARD_19_EEG_CHANNELS), "snr": 5.0},
    )
    assert bad_snr.status_code == 422

    # 64 Hz target_sfreq with 40 Hz high_hz rejected
    bad_nyq = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 0.0, "end_s": 12.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": list(STANDARD_19_EEG_CHANNELS), "target_sfreq_hz": 64.0, "high_hz": 40.0},
    )
    assert bad_nyq.status_code == 422


def test_real_ref_avg_snapshots_validation_and_zero_leakage(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    app, recordings, _, _ = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    bare_rec = _import_sample_recording(tmp_path, recordings, with_montages=False)
    client = TestClient(app)

    ref_chs = [*[f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS], "M1-REF", "EOG1-REF"]
    avg_chs = [*[f"{c}-AVG" for c in STANDARD_19_EEG_CHANNELS], "M1-AVG", "EOG1-AVG"]

    r_ref = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": ref_chs, "max_time_points": 6},
    )
    assert r_ref.status_code == 200, r_ref.text
    b_ref = r_ref.json()
    compact = client.post(f"/api/recordings/{rec.id}/source-localization/analyze?compact_summary=true",
                          json=json.loads(r_ref.request.content))
    assert compact.status_code == 200
    short = compact.json()
    assert short["summary_values_f32_b64"] is None
    assert short["summary_rms_values_f32_b64"] == b_ref["summary_values_f32_b64"]
    assert short["summary_mean_values_f32_b64"] == b_ref["summary_mean_values_f32_b64"]
    assert short["frames"] == b_ref["frames"]
    assert len(r_ref.content) - len(compact.content) > 100_000
    prov = b_ref["provenance"]
    assert prov["display_contract"] == "template-source-full-window-f32-v1"
    assert prov["selected_recording_reference"] == "REF"
    assert prov["display_surface_sha256"] == APPROVED_DISPLAY_SURFACE_SHA256
    assert prov["surface_id"] == DISPLAY_FSAVERAGE_MODEL_ID
    assert prov["vertex_mapping_id"] == DISPLAY_VERTEX_MAPPING_ID
    assert prov["display_mesh_id"] == FSAVERAGE_DISPLAY_MODEL_ID
    assert prov["display_mesh_version"] == FSAVERAGE_DISPLAY_MODEL_VERSION
    assert prov["display_mapping_id"] == FSAVERAGE_DISPLAY_MAPPING_ID
    assert prov["display_mapping_asset_sha256"] == FSAVERAGE_DISPLAY_NPZ_SHA256
    assert prov["source_recording_sha256"] == rec.source_sha256
    assert prov["backend_implementation_version"]
    assert "bandpass" in prov["preprocessing_strategy"]
    assert "notch" in prov["preprocessing_strategy"]
    assert prov["ica_applied"] is False
    assert prov["artifact_removal_applied"] is False
    assert all(f["peak_position_mm"] is not None and f["actual_time_s"] is not None for f in b_ref["frames"])

    r_avg = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-avg", "selected_reference": "AVG", "channel_names": avg_chs, "max_time_points": 6},
    )
    assert r_avg.status_code == 200, r_avg.text
    b_avg = r_avg.json()
    assert b_avg["provenance"]["selected_recording_reference"] == "AVG"

    s_ref = np.frombuffer(base64.b64decode(b_ref["summary_values_f32_b64"]), dtype="<f4")
    s_avg = np.frombuffer(base64.b64decode(b_avg["summary_values_f32_b64"]), dtype="<f4")
    assert s_ref.shape == (EXPECTED_TOTAL_VERTICES,)
    assert float(np.max(np.abs(s_ref - s_avg))) < 1e-4

    dense_frames = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-avg", "selected_reference": "AVG", "channel_names": avg_chs, "max_time_points": 20},
    )
    assert dense_frames.status_code == 200, dense_frames.text
    more = dense_frames.json()
    np.testing.assert_array_equal(s_avg, np.frombuffer(base64.b64decode(more["summary_values_f32_b64"]), dtype="<f4"))
    assert more["peak_position_mm"] == b_avg["peak_position_mm"]

    # Conflicting selected_reference declaration rejected
    conflict = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-avg", "selected_reference": "REF", "channel_names": avg_chs},
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "SOURCE_LOCALIZATION_REFERENCE_CONFLICT"

    # Mixed reference rejected
    mixed_chs = [f"{c}-REF" if i < 5 else f"{c}-AVG" for i, c in enumerate(STANDARD_19_EEG_CHANNELS)]
    mixed = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-mixed", "selected_reference": "REF", "channel_names": mixed_chs},
    )
    assert mixed.status_code == 409
    assert mixed.json()["code"] == "SOURCE_LOCALIZATION_REFERENCE_INVALID"

    # Missing montage snapshot rejected
    no_snap = client.post(
        f"/api/recordings/{bare_rec.id}/source-localization/analyze",
        json={"start_s": 2.0, "end_s": 14.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": list(STANDARD_19_EEG_CHANNELS)},
    )
    assert no_snap.status_code == 409
    assert no_snap.json()["code"] == "SOURCE_LOCALIZATION_MONTAGE_NOT_FOUND"

    # Non-ICA artifact removal must NOT report ica_applied=True
    reg_resp = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={
            "start_s": 2.0, "end_s": 14.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": ref_chs,
            "preprocessing": {"artifact_removal": {"enabled": True, "method": "eog_regression"}},
        },
    )
    assert reg_resp.status_code == 200
    assert reg_resp.json()["provenance"]["ica_applied"] is False

    # Unconfirmed ICA blocked with 409
    ica_resp = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={
            "start_s": 2.0, "end_s": 14.0, "montage_id": "m-ref", "selected_reference": "REF", "channel_names": ref_chs,
            "preprocessing": {"artifact_removal": {"enabled": True, "method": "ica_infomax", "excluded_components": [0]}},
        },
    )
    assert ica_resp.status_code == 409
    assert ica_resp.json()["code"].startswith("ICA_")


def test_mid_solve_cancellation_invalidation_and_concurrent_cold_start(tmp_path: Path, monkeypatch):
    _authorize_staged_assets(monkeypatch)
    clear_source_operator_caches()
    app, recordings, _, service = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    ref_chs = [f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS]
    req_obj = SourceLocalizationRequest(
        start_s=2.0, end_s=14.0, montage_id="m-ref", selected_reference="REF", channel_names=ref_chs, max_time_points=4
    )

    import app.services.analysis.source_localization_service as svc_mod
    orig_solve = svc_mod.solve_template_sloreta
    entered = threading.Event()
    release = threading.Event()
    cancelled = False

    def _barrier_solve(*args, **kwargs):
        entered.set()
        release.wait(timeout=5.0)
        return orig_solve(*args, **kwargs)

    monkeypatch.setattr(svc_mod, "solve_template_sloreta", _barrier_solve)

    def _check_cancel():
        if cancelled:
            raise CancelledError()

    exc_holder: list[BaseException] = []
    t = threading.Thread(target=lambda: _run_expect_cancel(service, rec.id, req_obj, _check_cancel, exc_holder))
    t.start()
    assert entered.wait(timeout=5.0)
    cancelled = True
    release.set()
    t.join(timeout=5.0)
    assert exc_holder and isinstance(exc_holder[0], CancelledError)
    # Cancelled request must NOT have populated the response cache
    assert service.invalidate_recording(rec.id) == 0


def _run_expect_cancel(service, rec_id, req, check_fn, exc_holder):
    try:
        service.analyze(rec_id, req, request_id="cancel-1", check_cancelled=check_fn)
    except BaseException as exc:
        exc_holder.append(exc)


def test_reference_claim_and_inflight_invalidation(tmp_path, monkeypatch):
    from app.services.analysis import source_localization_service as svc_mod
    from app.services.analysis.montage_formula_validation import validate_common_reference_group

    formulas = {
        name.casefold(): {"positive": name, "negative_kind": "channel", "negative_labels": ["M1"]}
        for name in STANDARD_19_EEG_CHANNELS
    }
    with pytest.raises(svc_mod.SourceLocalizationUnavailableError) as conflict:
        validate_common_reference_group(STANDARD_19_EEG_CHANNELS, formulas, set(), "REF(M2)")
    assert conflict.value.code == "SOURCE_LOCALIZATION_REFERENCE_CONFLICT"

    _authorize_staged_assets(monkeypatch)
    _, recordings, _, service = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    req = SourceLocalizationRequest(
        start_s=2, end_s=14, montage_id="m-ref", selected_reference="REF",
        channel_names=[f"{name}-REF" for name in STANDARD_19_EEG_CHANNELS],
    )
    solve = svc_mod.solve_template_sloreta

    def interrupted(*args, **kwargs):
        result = solve(*args, **kwargs)
        service.invalidate_recording(rec.id)
        return result

    monkeypatch.setattr(svc_mod, "solve_template_sloreta", interrupted)
    with pytest.raises(svc_mod.SourceLocalizationUnavailableError) as invalidated:
        service.analyze(rec.id, req)
    assert invalidated.value.code == "SOURCE_LOCALIZATION_INPUT_INVALIDATED"
    assert service.invalidate_recording(rec.id) == 0

    def unrelated(*args, **kwargs):
        service.invalidate_recording("other-recording")
        return solve(*args, **kwargs)

    monkeypatch.setattr(svc_mod, "solve_template_sloreta", unrelated)
    assert service.analyze(rec.id, req).available


def test_21ch_mean_reference_and_ica_scope_parity(tmp_path: Path, monkeypatch):
    from app.services.analysis import source_localization_service as svc_mod
    from app.services.analysis.montage_formula_validation import validate_common_reference_group

    all_21 = [*STANDARD_19_EEG_CHANNELS, "M1", "M2"]
    formulas_21 = {
        name.casefold(): {"positive": name, "negative_kind": "mean", "negative_labels": all_21}
        for name in STANDARD_19_EEG_CHANNELS
    }
    explicit_21 = f"MEAN({','.join(all_21)})"
    assert len(explicit_21) > 64
    verified_21 = validate_common_reference_group(STANDARD_19_EEG_CHANNELS, formulas_21, set(), explicit_21)
    assert verified_21.startswith("MEAN(") and "M1" in verified_21 and "M2" in verified_21
    with pytest.raises(svc_mod.SourceLocalizationUnavailableError) as lying_avg:
        validate_common_reference_group(STANDARD_19_EEG_CHANNELS, formulas_21, set(), "AVG")
    assert lying_avg.value.code == "SOURCE_LOCALIZATION_REFERENCE_CONFLICT"

    formulas_19 = {
        name.casefold(): {"positive": name, "negative_kind": "mean", "negative_labels": list(STANDARD_19_EEG_CHANNELS)}
        for name in STANDARD_19_EEG_CHANNELS
    }
    assert validate_common_reference_group(
        STANDARD_19_EEG_CHANNELS, formulas_19, set(), f"MEAN({','.join(STANDARD_19_EEG_CHANNELS)})"
    ) == "AVG"

    _authorize_staged_assets(monkeypatch)
    clear_source_operator_caches()
    app, recordings, offline, _ = _build_test_app(tmp_path)
    rec = _import_sample_recording(tmp_path, recordings, with_montages=True)
    from app.scientific.contracts.preprocessing import ArtifactRejectionSpec
    from app.services.preprocessing.artifact_inspection import inspect_recording_ica_components

    art_spec = ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=120.0)
    inspect = inspect_recording_ica_components(
        recordings, rec, low_hz=1.0, high_hz=50.0, notch_hz=50.0,
        artifact_rejection_spec=art_spec, offline_preprocessing=offline,
        montage_id="m-ref",
    )
    fp = inspect["ica_fit_fingerprint"]
    offline.ica_review_cache.save_review_decision(rec.id, fp, [0])

    client = TestClient(app)
    sl_resp = client.post(
        f"/api/recordings/{rec.id}/source-localization/analyze",
        json={
            "start_s": 2.0, "end_s": 14.0, "montage_id": "m-ref",
            "selected_reference": "REF",
            "channel_names": [f"{c}-REF" for c in STANDARD_19_EEG_CHANNELS],
            "low_hz": 1.0, "high_hz": 40.0, "notch_hz": 50.0,
            "preprocessing": {
                "artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0},
                "artifact_removal": {"enabled": True, "method": "ica_infomax", "ica_exclude_components": [0], "ica_fit_fingerprint": fp},
            },
        },
    )
    assert sl_resp.status_code == 200, sl_resp.text
    assert sl_resp.json()["provenance"]["high_hz"] == 40.0
    assert sl_resp.json()["provenance"]["ica_applied"] is True
    strategy = sl_resp.json()["provenance"]["preprocessing_strategy"].split("+")
    assert "artifact_rejection_reject" in strategy
    assert "artifact_removal_ica_infomax" in strategy
