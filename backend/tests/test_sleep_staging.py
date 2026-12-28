"""Unit, contract, and YASA integration tests for offline sleep staging."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
from threading import Event

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.main import app
from app.models.artifact_references import ChannelIdentitySelection, ChannelIdentityUpdate
from app.models.sleep_staging import SleepStagingRequest
from app.scientific.primitives.sleep_staging import (
    RawEnginePrediction,
    SleepStagingUnavailableError,
    compute_sleep_statistics,
    _normalize_probabilities,
    resolve_packaged_classifier,
    run_yasa_sleep_staging,
)
from app.services.analysis.sleep_staging_service import SleepStagingService
from app.services.recordings.recording_channel_roles import save_recording_identities
from app.services.recordings.recordings import RecordingService


def _write_wpf_recording(
    root: Path,
    *,
    channels: list[dict],
    sfreq: float = 128.0,
    duration_s: float = 305.0,
    gap_sample: int | None = None,
    with_sub1hz: bool = False,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    n_samples = int(round(duration_s * sfreq))
    n_channels = len(channels)
    t = np.arange(n_samples, dtype=np.float64) / sfreq
    signal = np.zeros((n_samples, n_channels), dtype=np.float64)
    for idx in range(n_channels):
        if with_sub1hz and idx == 0:
            signal[:, idx] = 40e-6 * np.sin(2.0 * np.pi * 0.6 * t) + 15e-6 * np.sin(2.0 * np.pi * 10.0 * t)
        else:
            signal[:, idx] = 20e-6 * np.sin(2.0 * np.pi * (8.0 + idx) * t)

    counters = np.arange(n_samples, dtype=np.float64)
    if gap_sample is not None and 0 < gap_sample < n_samples:
        counters[gap_sample:] += 20

    values = np.column_stack([signal, counters])
    manifest_channels = [
        {
            "StreamIndex": idx,
            "NativeChannelIndex": idx,
            "Label": ch["label"],
            "Unit": "V",
            "Kind": ch.get("kind", "Reference"),
        }
        for idx, ch in enumerate(channels)
    ]
    manifest_channels.append(
        {
            "StreamIndex": n_channels,
            "NativeChannelIndex": n_channels,
            "Label": "Counter",
            "Kind": "SampleCounter",
            "Unit": "count",
        }
    )

    snapshot = {
        "Id": "cap-sleep",
        "DeviceSignature": "sig-sleep",
        "Channels": [
            {
                "NativeChannelIndex": idx,
                "ExpectedKind": 2 if ch.get("kind") == "Bipolar" else 1,
                "ElectrodeLabel": ch["label"],
                "IsSelectedForDisplay": True,
                "DisplayOrder": idx,
                "PhysiologicalIdentity": ch.get("identity"),
            }
            for idx, ch in enumerate(channels)
            if ch.get("kind", "Reference") in {"Reference", "Bipolar"}
        ],
    }

    manifest = {
        "SessionId": "rec-sleep-1",
        "RecordingStartUtc": "2026-12-07T00:00:00+00:00",
        "SamplingRateHz": sfreq,
        "EegSignalUnit": "V",
        "Channels": manifest_channels,
        "HardwareConfiguration": {
            "channel_configuration_snapshot_json": json.dumps(snapshot),
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "recording-summary.json").write_text(json.dumps({"status": "completed"}), encoding="utf-8")
    with (root / "samples-000001.bin").open("wb") as stream:
        stream.write(struct.pack("<qiiq", 0, n_samples, values.shape[1], 0))
        values.astype("<f8").tofile(stream)
    return root


def _stub_runner(
    raw,
    eeg_name: str,
    eog_name: str | None,
    emg_name: str | None,
    classifier_path: Path,
    classifier_name: str,
    classifier_sha256: str,
) -> RawEnginePrediction:
    n_epochs = int((raw.n_times / raw.info["sfreq"]) // 30.0)
    stages = ["W" if i == 0 else ("R" if i == n_epochs - 1 else "N2") for i in range(n_epochs)]
    probs = [
        {
            "WAKE": 0.9 if s == "W" else 0.02,
            "N1": 0.04 if s == "N2" else 0.03,
            "N2": 0.9 if s == "N2" else 0.03,
            "N3": 0.02,
            "REM": 0.9 if s == "R" else 0.02,
        }
        for s in stages
    ]
    return RawEnginePrediction(
        stages=stages,
        probabilities=probs,
        statistics=None,
        engine_version="0.7.0",
        lightgbm_version="4.7.0",
        classifier_model_id=classifier_name,
        classifier_sha256=classifier_sha256,
    )


def test_primitive_enforces_duration_rate_and_finite_gates() -> None:
    short = np.zeros((100 * 299, 1), dtype=np.float64)
    with pytest.raises(SleepStagingUnavailableError) as short_exc:
        run_yasa_sleep_staging(short, 100.0, eeg_name="C4", engine_runner=_stub_runner)
    assert short_exc.value.code == "SLEEP_STAGING_RECORDING_TOO_SHORT"

    low_rate = np.zeros((80 * 300, 1), dtype=np.float64)
    with pytest.raises(SleepStagingUnavailableError) as rate_exc:
        run_yasa_sleep_staging(low_rate, 80.0, eeg_name="C4", engine_runner=_stub_runner)
    assert rate_exc.value.code == "SLEEP_STAGING_SAMPLING_RATE_TOO_LOW"

    nan_sig = np.zeros((100 * 300, 1), dtype=np.float64)
    nan_sig[500, 0] = np.nan
    with pytest.raises(SleepStagingUnavailableError) as gap_exc:
        run_yasa_sleep_staging(nan_sig, 100.0, eeg_name="C4", engine_runner=_stub_runner)
    assert gap_exc.value.code == "SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED"


def test_packaged_classifiers_exist_for_all_four_combinations() -> None:
    seen_names = set()
    for has_eog, has_emg in [(False, False), (True, False), (False, True), (True, True)]:
        name, path, sha = resolve_packaged_classifier(has_eog, has_emg)
        assert path.is_file()
        assert len(sha) == 64
        seen_names.add(name)
    assert seen_names == {
        "clf_eeg_lgb_0.5.0.joblib",
        "clf_eeg+eog_lgb_0.5.0.joblib",
        "clf_eeg+emg_lgb_0.5.0.joblib",
        "clf_eeg+eog+emg_lgb_0.5.0.joblib",
    }


@pytest.mark.parametrize("last_stage", [{}, {"N3": 0.0, "W": 0.0}, {"N3": 0.0, "unknown": 0.0}])
def test_invalid_probability_stage_sets_are_rejected(last_stage: dict[str, float]) -> None:
    with pytest.raises(SleepStagingUnavailableError) as exc:
        _normalize_probabilities({"WAKE": 0.7, "N1": 0.1, "N2": 0.1, "REM": 0.1, **last_stage})
    assert exc.value.code == "SLEEP_STAGING_ENGINE_UNAVAILABLE"


@pytest.mark.parametrize("engine_stats", [None, {"Lat_REM": 2.5}])
def test_rem_latency_uses_recording_clock(engine_stats: dict | None) -> None:
    assert compute_sleep_statistics(["W", "W", "N2", "N2", "N2", "R"], engine_stats).rem_latency_min == 2.5
    assert compute_sleep_statistics(["W"] * 10, None).rem_latency_min is None


def test_service_modality_modes_wideband_isolation_and_invalidation(tmp_path: Path) -> None:
    storage_dir = tmp_path / "storage"
    rec_service = RecordingService(storage_dir=storage_dir, database_path=tmp_path / "app.db")
    wpf_dir = _write_wpf_recording(
        tmp_path / "wpf_rec",
        channels=[
            {"label": "Fp1", "identity": {"primary_type": "eeg", "site": None, "secondary_uses": ["eog_proxy"]}},
            {"label": "C4", "identity": {"primary_type": "eeg", "site": None, "secondary_uses": []}},
            {"label": "EOG_L", "identity": {"primary_type": "dedicated_eog", "site": "left_eye", "secondary_uses": []}},
            {"label": "EMG_CHIN", "identity": {"primary_type": "emg", "site": "chin", "secondary_uses": []}},
            {"label": "EMG_LEG", "identity": {"primary_type": "emg", "site": "limb_left", "secondary_uses": []}},
            {"label": "Trigger", "kind": "Trigger"},
        ],
        with_sub1hz=True,
    )
    recording = rec_service.register_wpf_recording(str(wpf_dir))

    captured_low_hz: list[float] = []

    def _inspecting_runner(raw, eeg_name, eog_name, emg_name, path, name, sha):
        # Verify 0.6 Hz sub-1Hz component arrives unfiltered in Volts!
        sig_v = raw.get_data(picks=[eeg_name])[0]
        fft_mag = np.abs(np.fft.rfft(sig_v - np.mean(sig_v)))
        freqs = np.fft.rfftfreq(sig_v.size, d=1.0 / raw.info["sfreq"])
        captured_low_hz.append(float(freqs[int(np.argmax(fft_mag))]))
        return _stub_runner(raw, eeg_name, eog_name, emg_name, path, name, sha)

    call_count = 0

    def _counting_runner(*args):
        nonlocal call_count
        call_count += 1
        return _inspecting_runner(*args)

    service = SleepStagingService(rec_service, engine_runner=_counting_runner)

    # 1. Default full PSG: C4 + EOG_L + EMG_CHIN
    opts = service.get_options(recording.id)
    assert opts.is_eligible is True
    assert opts.recommended_eeg_channel == "C4"
    assert opts.predicted_modality_mode == "eeg_eog_emg"
    assert [c.name for c in opts.emg_channels] == ["EMG_CHIN"]  # limb_left excluded!
    assert opts.trailing_unscored_s == pytest.approx(5.0, abs=0.05)

    res_full = service.compute_sleep_staging(recording.id, SleepStagingRequest())
    assert res_full.provenance.modality_mode == "eeg_eog_emg"
    assert res_full.provenance.trailing_unscored_s == pytest.approx(5.0, abs=0.05)
    assert len(res_full.epochs) == 10
    assert call_count == 1

    # Cache hit
    service.compute_sleep_staging(recording.id, SleepStagingRequest())
    assert call_count == 1

    review = SleepStagingRequest(review={
        "original_digest": res_full.staging_digest, "first_epoch": 1,
        "end_exclusive": 9, "corrections": {"2": "R"},
    })
    revised = service.compute_sleep_staging(recording.id, review)
    assert revised.epochs[2].original_stage == res_full.epochs[2].stage
    assert revised.epochs[2].stage == "R" and revised.statistics.tib_min == 4
    assert revised.staging_digest != res_full.staging_digest
    assert service.compute_sleep_staging(recording.id, SleepStagingRequest()) == res_full
    review.review.original_digest = "0" * 64
    with pytest.raises(SleepStagingUnavailableError, match="复核"):
        service.compute_sleep_staging(recording.id, review)
    assert call_count == 1

    # 2. Switch EOG to Fp1 proxy + Chin EMG -> eeg_eog_proxy_emg
    res_proxy_emg = service.compute_sleep_staging(
        recording.id, SleepStagingRequest(eog_source_key="Fp1")
    )
    assert res_proxy_emg.provenance.modality_mode == "eeg_eog_proxy_emg"

    # 3. Disable EMG -> eeg_eog & eeg_eog_proxy
    res_eog = service.compute_sleep_staging(
        recording.id, SleepStagingRequest(emg_source_key="none")
    )
    assert res_eog.provenance.modality_mode == "eeg_eog"
    res_proxy = service.compute_sleep_staging(
        recording.id, SleepStagingRequest(eog_source_key="Fp1", emg_source_key="none")
    )
    assert res_proxy.provenance.modality_mode == "eeg_eog_proxy"

    # 4. Disable EOG, keep EMG -> eeg_emg
    res_emg = service.compute_sleep_staging(
        recording.id, SleepStagingRequest(eog_source_key="none")
    )
    assert res_emg.provenance.modality_mode == "eeg_emg"

    # 5. Disable both -> eeg_only
    res_only = service.compute_sleep_staging(
        recording.id, SleepStagingRequest(eog_source_key="none", emg_source_key="none")
    )
    assert res_only.provenance.modality_mode == "eeg_only"

    # 6. Identical Fp1 as both EEG and EOG proxy rejected
    with pytest.raises(SleepStagingUnavailableError) as dup_exc:
        service.compute_sleep_staging(
            recording.id, SleepStagingRequest(eeg_channel="Fp1", eog_source_key="Fp1")
        )
    assert dup_exc.value.code == "SLEEP_STAGING_CHANNEL_INVALID"

    # 7. Sub-1Hz slow wave preserved (if Fp1 selected, 0.6 Hz is at index 0)
    service.compute_sleep_staging(
        recording.id, SleepStagingRequest(eeg_channel="Fp1", eog_source_key="none", emg_source_key="none")
    )
    assert any(abs(freq - 0.6) < 0.05 for freq in captured_low_hz)

    # 8. Cache clear triggers recompute
    before = call_count
    service.clear_caches()
    service.compute_sleep_staging(recording.id, SleepStagingRequest())
    assert call_count == before + 1

    # 9. Identity change invalidates cache
    save_recording_identities(
        rec_service,
        recording,
        ChannelIdentityUpdate(
            source_sha256=recording.source_sha256,
            channels=[
                ChannelIdentitySelection(name="Fp1", source_key="native:0", primary_type="eeg", site=None, secondary_uses=["eog_proxy"]),
                ChannelIdentitySelection(name="C4", source_key="native:1", primary_type="eeg", site=None, secondary_uses=[]),
                ChannelIdentitySelection(name="EOG_L", source_key="native:2", primary_type="unconfirmed", site=None, secondary_uses=[]),
                ChannelIdentitySelection(name="EMG_CHIN", source_key="native:3", primary_type="unconfirmed", site=None, secondary_uses=[]),
                ChannelIdentitySelection(name="EMG_LEG", source_key="native:4", primary_type="emg", site="limb_left", secondary_uses=[]),
            ],
        ),
    )
    res_after_edit = service.compute_sleep_staging(recording.id, SleepStagingRequest())
    assert res_after_edit.provenance.modality_mode == "eeg_eog_proxy"


def test_cache_clear_starts_a_new_flight_while_old_inference_is_running(tmp_path: Path) -> None:
    rec_service = RecordingService(storage_dir=tmp_path / "storage", database_path=tmp_path / "app.db")
    wpf_dir = _write_wpf_recording(
        tmp_path / "wpf", channels=[{"label": "C4", "identity": {"primary_type": "eeg"}}],
    )
    recording = rec_service.register_wpf_recording(str(wpf_dir))
    first_running, release_first = Event(), Event()

    def pause_first(*args):
        if not first_running.is_set():
            first_running.set()
            assert release_first.wait(10)
        return _stub_runner(*args)

    service = SleepStagingService(rec_service, engine_runner=pause_first)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(service.compute_sleep_staging, recording.id, SleepStagingRequest())
        try:
            assert first_running.wait(5)
            service.clear_caches()
            second = pool.submit(service.compute_sleep_staging, recording.id, SleepStagingRequest()).result(timeout=5)
        finally:
            release_first.set()
        assert first.result(timeout=5) is not second
    cached_copy = service.compute_sleep_staging(recording.id, SleepStagingRequest())
    assert cached_copy == second and cached_copy is not second
    second.epochs.clear()
    assert service.compute_sleep_staging(recording.id, SleepStagingRequest()) == cached_copy


def test_real_yasa_endpoint_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    storage_dir = tmp_path / "storage"
    rec_service = RecordingService(storage_dir=storage_dir, database_path=tmp_path / "app.db")
    wpf_dir = _write_wpf_recording(
        tmp_path / "wpf_real",
        channels=[
            {"label": "C4", "identity": {"primary_type": "eeg", "site": None, "secondary_uses": []}},
            {"label": "Fp1", "identity": {"primary_type": "eeg", "site": None, "secondary_uses": ["eog_proxy"]}},
        ],
        sfreq=100.02,
        duration_s=300.0,
    )
    recording = rec_service.register_wpf_recording(str(wpf_dir))
    real_service = SleepStagingService(rec_service)
    monkeypatch.setattr(app.state, "sleep_staging_service", real_service)

    client = TestClient(app)
    opt_resp = client.get(f"/api/recordings/{recording.id}/sleep-staging/options")
    assert opt_resp.status_code == 200
    assert opt_resp.json()["is_eligible"]
    assert opt_resp.json()["epoch_count"] == 10
    assert opt_resp.json()["predicted_modality_mode"] == "eeg_eog_proxy"

    post_resp = client.post(f"/api/recordings/{recording.id}/sleep-staging", json={})
    assert post_resp.status_code == 200
    body = post_resp.json()
    assert len(body["epochs"]) == 10
    assert body["epochs"][-1]["end_s"] == 300
    assert body["provenance"]["trailing_unscored_s"] == 0
    assert body["provenance"]["classifier_model_id"] == "clf_eeg+eog_lgb_0.5.0.joblib"
    assert body["provenance"]["modality_mode"] == "eeg_eog_proxy"
    assert body["statistics"]["epoch_count"] == 10


@pytest.mark.parametrize("column", [0, 1, 2])
def test_flat_epoch_blocks_prediction_before_model(column):
    data = np.random.default_rng(7).normal(0, 10e-6, (30000, 3))
    data[3000:6000, column] = 0 if column == 0 else 1e-6
    with pytest.raises(SleepStagingUnavailableError) as error:
        run_yasa_sleep_staging(data, 100, eeg_name="C4", eog_name="LOC", emg_name="Chin",
                               engine_runner=lambda *_: pytest.fail("flat channel passed gate"))
    assert error.value.code == "SLEEP_STAGING_FLAT_SIGNAL"
    assert "第 2" in str(error.value)
