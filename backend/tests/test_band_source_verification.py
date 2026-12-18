"""Contract, DTO parity, PSD band alignment, and verification-schema tests."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import sys

import numpy as np
import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models.source_localization import (
    SOLVER_EFFECTIVE_REFERENCE,
    SourceLocalizationFrameDto,
    SourceLocalizationProvenanceDto,
    SourceLocalizationRequest,
    SourceLocalizationResponse,
)
from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ
from app.scientific.primitives import SOURCE_LOCALIZATION_UNIT, STANDARD_19_EEG_CHANNELS
from app.services.analysis.source_localization_bands import SOURCE_LOCALIZATION_BAND_PRESETS
from app.services.analysis.source_localization_sampling import (
    compute_resampling_ratio,
    resample_clean_runs_and_sample_slots,
    validate_and_slice_window,
)
from scripts.band_source_verification_schema import (
    EXPECTED_SCENARIO_IDS,
    MATRIX_SCENARIOS,
    compute_bundle_verdict,
    validate_verification_bundle,
    write_bundle_artifacts,
)


def _valid_bundle() -> dict:
    sha = "a" * 64
    rows = [
        {
            "scenario_id": s.scenario_id,
            "band_id": s.band_id,
            "low_hz": s.low_hz,
            "high_hz": s.high_hz,
            "reference": s.reference,
            "preprocessing_enabled": s.preprocessing_enabled,
            "status": "PASS",
            "effective_mask_sha256": sha,
            "ica_applied": s.preprocessing_enabled,
            "ica_fit_fingerprint": sha[:24] if s.preprocessing_enabled else None,
            "ica_decision_digest": sha if s.preprocessing_enabled else None,
            "reason": "",
            "clean_sample_ratio": 1.0,
            "effective_sample_ratio": 1.0,
            "effective_clean_duration_s": 20.0,
            "summary_sample_count": 5000,
            "rms_peak_hemi": "lh",
            "rms_peak_vertex_index": 100,
            "rms_peak_value": 12.5,
            "mean_peak_value": 10.2,
            "max_abs_err_rms": 1e-6,
            "max_abs_err_mean": 1e-6,
            "first_solve_ms": 1200.0,
            "cache_hit_ms": 15.0,
        }
        for s in MATRIX_SCENARIOS
    ]
    return {
        "edf_sha256_before": sha,
        "edf_sha256_after": sha,
        "checks_passed": True,
        "desktop_visual_verified": True,
        "verdict": "PASS",
        "rows": rows,
    }


def test_28_scenario_schema_and_strict_bundle_validation(tmp_path: Path):
    assert len(MATRIX_SCENARIOS) == 28
    assert len(set(EXPECTED_SCENARIO_IDS)) == 28

    bundle = _valid_bundle()
    assert validate_verification_bundle(bundle) == []
    write_bundle_artifacts(tmp_path / "out", bundle, {"git_head": "test"})
    assert (tmp_path / "out" / "matrix_results.json").is_file()
    assert (tmp_path / "out" / "matrix_index.csv").is_file()
    assert (tmp_path / "out" / "environment_manifest.json").is_file()

    # Missing row rejected
    missing = _valid_bundle()
    missing["rows"] = missing["rows"][:-1]
    assert any("Missing scenario_id" in e for e in validate_verification_bundle(missing))

    # Duplicate row rejected
    dup = _valid_bundle()
    dup["rows"][-1]["scenario_id"] = "B01"
    assert any("Duplicate" in e for e in validate_verification_bundle(dup))

    # BLOCKED without reason rejected
    blocked_no_reason = _valid_bundle()
    blocked_no_reason["rows"][1]["status"] = "BLOCKED"
    blocked_no_reason["rows"][1]["reason"] = ""
    blocked_no_reason["verdict"] = "BLOCKED"
    assert any("non-empty reason" in e for e in validate_verification_bundle(blocked_no_reason))

    # False PASS when a row is BLOCKED or desktop_visual_verified is False rejected
    false_pass = _valid_bundle()
    false_pass["rows"][1]["status"] = "BLOCKED"
    false_pass["rows"][1]["reason"] = "ICA_HUMAN_REVIEW_DECISION_MISSING"
    assert any("False PASS" in e for e in validate_verification_bundle(false_pass))

    false_pass_ui = _valid_bundle()
    false_pass_ui["desktop_visual_verified"] = False
    assert any("False PASS" in e for e in validate_verification_bundle(false_pass_ui))
    assert compute_bundle_verdict(false_pass_ui["rows"], checks_passed=True, desktop_visual_verified=False, edf_hash_intact=True) == "BLOCKED"

    # Hash mutation rejected
    mutated = _valid_bundle()
    mutated["edf_sha256_after"] = "b" * 64
    assert any("mutated" in e for e in validate_verification_bundle(mutated))

    # Non-finite value rejected
    nan_bundle = _valid_bundle()
    nan_bundle["rows"][0]["max_abs_err_rms"] = float("nan")
    assert any("Non-finite" in e for e in validate_verification_bundle(nan_bundle))


@pytest.mark.parametrize("field,value", [
    ("reference", "AVG"), ("ica_applied", False), ("ica_decision_digest", "abc"),
    ("effective_mask_sha256", None), ("max_abs_err_mean", None),
])
def test_verified_rows_require_matching_evidence(field, value):
    bundle = _valid_bundle()
    bundle["rows"][1][field] = value
    assert validate_verification_bundle(bundle)
    skipped = _valid_bundle()
    skipped["checks_passed"] = None
    assert validate_verification_bundle(skipped)


def test_review_replay_keeps_original_identity_digest_and_model(tmp_path):
    from scripts.band_source_verification_checks import load_human_ica_decision, stage_reviewed_models

    fp = "1" * 24
    folder = tmp_path / "original"
    folder.mkdir()
    record = dict(schema_version=1, recording_id="original", ica_fit_fingerprint=fp,
                  confirmed_at="2026-12-17T10:00:00+00:00", user_excluded_components=[0],
                  component_decisions=[dict(component_index=0, user_excluded=True, label="眼电")])
    path = folder / f"{fp}.decision.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    original = path.read_bytes()
    assert load_human_ica_decision(folder, "other", fp)[0] is None
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert load_human_ica_decision(tmp_path, "original", fp) == ([0], hashlib.sha256(canonical.encode()).hexdigest())
    storage = tmp_path / "isolated"
    assert not stage_reviewed_models(tmp_path, storage, "original")
    (folder / f"{fp}-ica.fif").write_bytes(b"fixture")
    meta = dict(fingerprint=fp, fif_sha256=hashlib.sha256(b"fixture").hexdigest())
    (folder / f"{fp}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert stage_reviewed_models(tmp_path, storage, "original") == {fp}
    assert (storage / ".ica-review-models" / "original" / path.name).read_bytes() == original
    assert path.read_bytes() == original


def test_synthetic_review_survives_isolated_reimport(tmp_path):
    from app.scientific.contracts.preprocessing import ArtifactRejectionSpec
    from app.services.preprocessing.artifact_inspection import inspect_recording_ica_components
    from scripts.band_source_verification_checks import stage_reviewed_models, load_human_ica_decision
    from scripts.run_source_localization_real_trial import _import_with_snapshots
    from tests.test_source_localization_api import _build_test_app, _write_edf

    labels = list(STANDARD_19_EEG_CHANNELS)
    data = np.random.default_rng(123).normal(0, 8e-6, (4000, len(labels)))
    raw = _write_edf(tmp_path / "synthetic.edf", data, labels, 250).read_bytes()
    for step in ("fixture", "replay"):
        _, recordings, prep, _ = _build_test_app(tmp_path / step)
        rec = _import_with_snapshots(recordings, "synthetic.edf", raw, labels, verification_id="synthetic")
        if step == "replay":
            assert stage_reviewed_models(original, recordings.storage_dir, rec.id) == {fp}
        inspection = inspect_recording_ica_components(
            recordings, rec, low_hz=1.0, high_hz=50.0, notch_hz=50.0,
            artifact_rejection_spec=ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=120.0),
            offline_preprocessing=prep, montage_id="trial-ref",
        )
        if step == "fixture":
            fp = inspection["ica_fit_fingerprint"]
            original = recordings.storage_dir / ".ica-review-models"
            decision = prep.ica_review_cache.save_review_decision(rec.id, fp, [0])
        else:
            assert inspection["ica_fit_fingerprint"] == fp
            assert inspection["ica_cache_hit"]
            assert inspection["saved_decision"] == decision
            assert load_human_ica_decision(original, rec.id, fp)[0] == [0]


def test_api_wpf_dto_parity_psd_bands_and_dimensionless_invariants():
    cs_path = (
        REPO_ROOT
        / "desktop-client"
        / "BrainPlatform.Desktop"
        / "Modules"
        / "Algorithms"
        / "Contracts"
        / "SourceLocalizationContracts.cs"
    )
    cs_text = cs_path.read_text(encoding="utf-8")

    def _extract_cs_json_fields(record_name: str) -> set[str]:
        m = re.search(rf"public sealed record {record_name}\((.*?)\);", cs_text, flags=re.DOTALL)
        assert m is not None, f"Missing C# record {record_name}"
        return set(re.findall(r'\[property:\s*JsonPropertyName\("([^"]+)"\)\]', m.group(1)))

    for py_model, cs_record in (
        (SourceLocalizationRequest, "SourceLocalizationRequest"),
        (SourceLocalizationFrameDto, "SourceLocalizationFrameDto"),
        (SourceLocalizationProvenanceDto, "SourceLocalizationProvenanceDto"),
        (SourceLocalizationResponse, "SourceLocalizationResponse"),
    ):
        py_fields = set(py_model.model_fields.keys())
        cs_fields = _extract_cs_json_fields(cs_record)
        missing_in_cs = sorted(py_fields - cs_fields)
        assert not missing_in_cs, f"{cs_record} missing JSON fields from {py_model.__name__}: {missing_in_cs}"

    # Shared PSD bands match FREQUENCY_BANDS_HZ
    psd_map = {name: (float(lo), float(hi)) for name, lo, hi in FREQUENCY_BANDS_HZ}
    for band_id in ("delta", "theta", "alpha", "beta"):
        assert SOURCE_LOCALIZATION_BAND_PRESETS[band_id][:2] == psd_map[band_id]

    # Dimensionless unit and solver reference invariants
    assert "dimensionless" in SOURCE_LOCALIZATION_UNIT
    for forbidden in ("µV", "uV", "A²m²", "pA·m", "Am"):
        assert forbidden not in SOURCE_LOCALIZATION_UNIT
    assert SOLVER_EFFECTIVE_REFERENCE == "average_reference_projection"
    assert len(STANDARD_19_EEG_CHANNELS) == 19


def test_different_clock_grid_300hz_to_250hz_unrounded_alignment():
    orig_sfreq = 300.0
    n_samples = 1800  # 6.0 s
    sub_data = np.arange(n_samples, dtype=np.float64)[:, None] * np.ones((1, 2))
    valid_mask = np.ones(n_samples, dtype=bool)
    s_idx, e_idx, a_start, a_end = validate_and_slice_window(n_samples, orig_sfreq, 0.0, 6.0)
    up, down, eff_sfreq, resampled = compute_resampling_ratio(orig_sfreq, 250.0, 40.0)
    assert (up, down, eff_sfreq, resampled) == (5, 6, 250.0, True)

    win = resample_clean_runs_and_sample_slots(
        sub_data,
        valid_mask,
        start_sample=s_idx,
        end_sample=e_idx,
        orig_sfreq=orig_sfreq,
        actual_start_s=a_start,
        actual_end_s=a_end,
        max_time_points=12,
        up=up,
        down=down,
        resampling_applied=resampled,
    )
    for slot in win.slots:
        assert slot.available and slot.actual_time_s is not None
        # Actual time lies on exact 250 Hz grid (multiples of 1/250 s = 0.004 s)
        grid_steps = slot.actual_time_s * eff_sfreq
        assert math.isclose(grid_steps, round(grid_steps), abs_tol=1e-6)
        # Same-run nearest original sample index matches actual_time_s * orig_sfreq within 1 sample
        assert abs(slot.sample_index - round(slot.actual_time_s * orig_sfreq)) <= 1


def test_human_ica_decision_loader_never_auto_confirms(tmp_path: Path):
    import json
    from types import SimpleNamespace
    from app.services.preprocessing.ica_review_decision import build_ica_decision_record
    from scripts.band_source_verification_checks import load_human_ica_decision

    fp = "a1b2c3d4e5f6a1b2c3d4e5f6"
    # Missing dir or missing decision -> None + BLOCKED reason
    exc, reason = load_human_ica_decision(None, "rec-1", fp)
    assert exc is None and "ICA_HUMAN_REVIEW_DECISION_MISSING" in reason
    exc2, reason2 = load_human_ica_decision(tmp_path, "rec-1", fp)
    assert exc2 is None and "ICA_HUMAN_REVIEW_DECISION_MISSING" in reason2

    # Valid human-confirmed decision file loads cleanly
    fake_model = SimpleNamespace(
        component_scores=(
            {"component_index": 0, "iclabel_label": "eye blink", "iclabel_probability": 0.9},
            {"component_index": 1, "iclabel_label": "brain", "iclabel_probability": 0.85},
            {"component_index": 2, "iclabel_label": "muscle artifact", "iclabel_probability": 0.8},
        ),
        recommended_exclude_components=(0,),
        classifier_method="eog_ecg_correlation",
        classifier_status="fallback_eog_ecg",
        classifier_version="test",
        onnxruntime_version=None,
        iclabel_model_sha256=None,
        recommendation_rule_version="v2",
        ica_algorithm="extended_infomax",
        fit_bandpass_hz=(1.0, 100.0),
        fit_notch_hz=50.0,
        sampling_rate_hz=250.0,
        sample_count=4000,
        channel_names=("Fp1-REF",),
        eog_channels_used=("Fp1-REF",),
        ecg_channels_used=(),
    )
    rec = build_ica_decision_record("rec-1", fp, fake_model, [0, 2])
    (tmp_path / f"{fp}.decision.json").write_text(json.dumps(rec), encoding="utf-8")
    loaded, digest = load_human_ica_decision(tmp_path, "rec-1", fp)
    assert loaded == [0, 2] and len(digest) >= 16
