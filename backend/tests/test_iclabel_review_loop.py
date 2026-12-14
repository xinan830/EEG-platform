"""Targeted tests for Phase 1 ICLabel review loop persistence, overrides, and stale fingerprint gating."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.preprocessing import router as preprocessing_router
from app.services.preprocessing.ica_review_cache import IcaReviewCache


def _fake_model(n_components: int = 3):
    return SimpleNamespace(
        ica=SimpleNamespace(save=lambda *a, **k: None),
        channel_names=("F3", "F4", "O1"),
        sampling_rate_hz=250.0,
        sample_count=5000,
        eog_channels_used=("Fp1",),
        eog_channel_source="frontal_eeg_proxy",
        ecg_channels_used=(),
        recommended_exclude_components=(0,),
        component_scores=(
            {
                "component_index": 0,
                "iclabel_label": "eye blink",
                "iclabel_probability": 0.94,
                "iclabel_probabilities": {"eye blink": 0.94, "brain": 0.03},
                "recommended_exclude": True,
                "recommendation_reasons": ("iclabel_high_confidence_artifact",),
            },
            {
                "component_index": 1,
                "iclabel_label": "brain",
                "iclabel_probability": 0.88,
                "iclabel_probabilities": {"brain": 0.88, "other": 0.12},
                "recommended_exclude": False,
                "recommendation_reasons": (),
            },
            {
                "component_index": 2,
                "iclabel_label": "other",
                "iclabel_probability": 0.70,
                "iclabel_probabilities": {"other": 0.70, "brain": 0.20},
                "recommended_exclude": False,
                "recommendation_reasons": (),
            },
        )[:n_components],
        ica_algorithm="extended_infomax",
        fit_bandpass_hz=(1.0, 100.0),
        fit_notch_hz=50.0,
        classifier_method="iclabel_onnx",
        classifier_status="ready",
        classifier_version="mne-icalabel-0.10.0",
        onnxruntime_version="1.32.0",
        iclabel_model_sha256="deadbeef12345678",
        recommendation_rule_version="iclabel-rec-v2-brain-guard",
    )


def test_ica_review_decision_separates_recommendation_user_override_and_stale_gate(tmp_path: Path):
    cache = IcaReviewCache(storage_dir=tmp_path / "ica_cache")
    rec_id = "rec-ica-1"
    fp = "a1b2c3d4e5f60718293a4b5c"
    token = cache.publication_token(rec_id)
    cache.put(fp, _fake_model(), recording_id=rec_id, token=token)

    app = FastAPI()
    app.include_router(preprocessing_router)
    app.state.recording_service = SimpleNamespace(
        require_recording=lambda rid: SimpleNamespace(id=rid) if rid == rec_id else (_ for _ in ()).throw(KeyError(rid))
    )
    app.state.offline_scientific_preprocessing_service = SimpleNamespace(ica_review_cache=cache)
    app.state.audit_service = SimpleNamespace(record=lambda *a, **k: None)
    client = TestClient(app)

    # User rejects recommendation [0] and keeps all ([]), or overrides to [2]
    resp = client.post(
        f"/api/recordings/{rec_id}/preprocessing/ica-review-decision",
        json={"ica_fit_fingerprint": fp, "user_excluded_components": []},
    )
    assert resp.status_code == 200
    dec = resp.json()["decision"]
    assert dec["recommended_exclude_components"] == [0]
    assert dec["user_excluded_components"] == []
    assert dec["override_removed_components"] == [0]
    assert dec["override_added_components"] == []
    assert dec["iclabel_model_sha256"] == "deadbeef12345678"

    # Reopen returns persisted user choice
    get_resp = client.get(f"/api/recordings/{rec_id}/preprocessing/ica-review-decision", params={"ica_fit_fingerprint": fp})
    assert get_resp.status_code == 200
    assert get_resp.json()["available"] is True
    assert get_resp.json()["is_stale"] is False
    assert get_resp.json()["decision"]["user_excluded_components"] == []

    invalid_fp = client.get(
        f"/api/recordings/{rec_id}/preprocessing/ica-review-decision",
        params={"ica_fit_fingerprint": "../../outside"},
    )
    assert invalid_fp.status_code == 422

    # Out-of-range component index -> 422
    bad_idx = client.post(
        f"/api/recordings/{rec_id}/preprocessing/ica-review-decision",
        json={"ica_fit_fingerprint": fp, "user_excluded_components": [99]},
    )
    assert bad_idx.status_code == 422

    # Unknown or invalidated fingerprint -> 409 ICA_REVIEW_FINGERPRINT_STALE
    stale = client.post(
        f"/api/recordings/{rec_id}/preprocessing/ica-review-decision",
        json={"ica_fit_fingerprint": "000000000000000000000000", "user_excluded_components": [0]},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "ICA_REVIEW_FINGERPRINT_STALE"

    # Recording invalidation clears decision
    cache.invalidate_recording(rec_id)
    after_inv = client.get(f"/api/recordings/{rec_id}/preprocessing/ica-review-decision", params={"ica_fit_fingerprint": fp})
    assert after_inv.status_code == 200
    assert after_inv.json()["available"] is False
    assert after_inv.json()["is_stale"] is True
