"""Tests for SpikeNet2 contracts, input primitives, asset gate, and PyTorch-free backend."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from pydantic import ValidationError
import pytest

from app.models.spikenet2_ied import (
    SpikeNet2CandidatePageResponse,
    SpikeNet2CreateCandidateVersionRequest,
    SpikeNet2CreateRunRequest,
    SpikeNet2EligibilityResponse,
    SpikeNet2ModelManifest,
    SpikeNet2ReviewPatchRequest,
)
from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_BIPOLAR_18_PAIRS,
    SPIKENET2_CONTRACT_VERSION,
    SPIKENET2_MONO_19_CHANNELS,
)
from app.scientific.primitives.spikenet2_input import (
    build_spikenet2_37_montage,
    plan_spikenet2_grid_windows,
    preprocess_spikenet2_window,
    resolve_spikenet2_19_channels,
    volts_to_microvolts_once,
)
from app.scientific.primitives.spikenet2_runtime import (
    SpikeNet2OnnxEngine,
    inspect_spikenet2_model,
    reset_spikenet2_runtime_cache,
    resolve_spikenet2_model_dir,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent


def _synthetic_19ch_uv(seed: int = 42, amplitude_uv: float = 80.0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(128, dtype=np.float64) / 128.0
    base = amplitude_uv * np.sin(2.0 * np.pi * 10.0 * t)[None, :]
    offsets = np.linspace(-15.0, 15.0, 19)[:, None]
    return base + offsets + rng.normal(0.0, 5.0, size=(19, 128))


def test_gitignore_and_assets_exclude_spikenet2_weights():
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "/下载/" in gitignore
    assert "/storage/models/" in gitignore
    assets_dir = BACKEND_ROOT / "app" / "assets"
    leaked = [p for p in assets_dir.rglob("*") if "spikenet" in p.name.lower() or p.suffix.lower() in {".ckpt", ".pt", ".pth"}]
    assert not leaked, f"Unauthorized SpikeNet2 assets inside app/assets: {leaked}"


def test_request_dtos_reject_unknown_model_override_parameters():
    with pytest.raises(ValidationError):
        SpikeNet2CreateRunRequest.model_validate({"start_s": 0.0, "end_s": 10.0, "montage_id": "avg"})
    with pytest.raises(ValidationError):
        SpikeNet2CreateRunRequest.model_validate({"start_s": 0.0, "end_s": 10.0, "high_cut_hz": 40.0})
    with pytest.raises(ValidationError):
        SpikeNet2CreateRunRequest.model_validate({"start_s": 0.0, "end_s": 10.0, "ica_enabled": True})
    with pytest.raises(ValidationError):
        SpikeNet2CreateRunRequest.model_validate({"start_s": 0.0, "end_s": 10.0, "model_path": "evil.onnx"})
    with pytest.raises(ValidationError):
        SpikeNet2CreateRunRequest.model_validate({"start_s": 10.0, "end_s": 10.0})
    valid = SpikeNet2CreateRunRequest(start_s=1.25, end_s=12.5)
    assert valid.model_dump() == {"start_s": 1.25, "end_s": 12.5, "shared_reference_confirmed": False,
                                  "assume_shared_reference": False, "split_peaks": False, "bandpass_notch": False}
    for bad_bool in ("false", 1, 0, "yes", None):
        with pytest.raises(ValidationError):
            SpikeNet2CreateRunRequest.model_validate({"bandpass_notch": bad_bool})
        with pytest.raises(ValidationError):
            SpikeNet2CreateRunRequest.model_validate({"shared_reference_confirmed": bad_bool})
        with pytest.raises(ValidationError):
            SpikeNet2CreateCandidateVersionRequest.model_validate(
                {"generation_threshold": 0.5, "merge_gap_s": 0.5, "split_peaks": bad_bool}
            )
    with pytest.raises(ValidationError):
        SpikeNet2CreateCandidateVersionRequest.model_validate(
            {"generation_threshold": 0.5, "merge_gap_s": 0.5, "extra_flag": True}
        )
    cand_default = SpikeNet2CreateCandidateVersionRequest(generation_threshold=0.5, merge_gap_s=0.5)
    assert cand_default.split_peaks is False


def test_dto_roundtrip_serialization():
    review = SpikeNet2ReviewPatchRequest(expected_revision=0, status="confirmed", note="典型棘慢波")
    assert SpikeNet2ReviewPatchRequest.model_validate_json(review.model_dump_json()) == review

    cand_req = SpikeNet2CreateCandidateVersionRequest(generation_threshold=0.5, merge_gap_s=0.5)
    assert SpikeNet2CreateCandidateVersionRequest.model_validate_json(cand_req.model_dump_json()) == cand_req

    elig = SpikeNet2EligibilityResponse.model_validate({
        "recording_id": "rec-1",
        "is_eligible": False,
        "source_sfreq_hz": 250.0,
        "duration_s": 120.0,
        "issues": [{"code": "SPIKENET2_MISSING_REQUIRED_CHANNELS", "message": "missing O2", "channels": ["O2"]}],
        "model": {
            "available": False,
            "code": "SPIKENET2_MODEL_MISSING",
            "message": "missing",
            "contract_version": SPIKENET2_CONTRACT_VERSION,
        },
    })
    assert elig.issues[0].channels == ["O2"]

    page = SpikeNet2CandidatePageResponse.model_validate({
        "version": {
            "version_id": "v1",
            "run_id": "r1",
            "generation_threshold": 0.5,
            "merge_gap_s": 0.5,
            "max_suppressed_channels": 36,
            "candidate_count": 1,
            "confirmed_count": 0,
            "excluded_count": 0,
            "valid_coverage_min": 2.0,
            "candidate_density_per_min": 0.5,
            "confirmed_density_per_min": 0.0,
            "created_at": "2026-12-28T00:00:00Z",
        },
        "display_min_score": 0.6,
        "total_candidates": 1,
        "filtered_count": 1,
        "page": 1,
        "page_size": 50,
        "items": [],
    })
    assert page.version.candidate_density_per_min == 0.5

    from app.models.spikenet2_ied import SpikeNet2ExportMetadataDto
    # Legacy export metadata without rules_version or max_suppressed_channels stays readable.
    legacy_meta = SpikeNet2ExportMetadataDto.model_validate({
        "recording_id": "rec-1",
        "run_id": "r1",
        "candidate_version_id": "v1",
        "contract_version": SPIKENET2_CONTRACT_VERSION,
        "model_version": "1.0.0",
        "onnx_sha256": "a" * 64,
        "inference_key": "k1",
        "quality_mask_version": "spikenet2-quality-v1",
        "generation_threshold": 0.5,
        "merge_gap_s": 0.5,
        "valid_coverage_s": 60.0,
    })
    assert legacy_meta.max_suppressed_channels == 36
    assert legacy_meta.rules_version == "spikenet2-candidate-v1-uncalibrated"
    assert SpikeNet2ExportMetadataDto.model_validate_json(legacy_meta.model_dump_json()) == legacy_meta


def test_channel_resolution_handles_aliases_exclusions_and_failures():
    shuffled = list(reversed(SPIKENET2_MONO_19_CHANNELS))
    shuffled[shuffled.index("T3")] = "T7"
    shuffled[shuffled.index("T6")] = "P8-REF"
    shuffled.extend(["ECG", "EOG1", "M1", "M2", "Oz"])
    units = {name: "V" for name in shuffled}

    mapping, issues = resolve_spikenet2_19_channels(shuffled, unit_by_channel=units)
    assert mapping is not None and not issues, issues
    assert mapping.canonical_channels == SPIKENET2_MONO_19_CHANNELS
    assert mapping.alias_map == {"T7": "T3", "P8-REF": "T6"}
    assert set(mapping.excluded_channels) == {"ECG", "EOG1", "M1", "M2", "Oz"}

    # Alias collision
    col_names = list(SPIKENET2_MONO_19_CHANNELS) + ["T7"]
    _, issues = resolve_spikenet2_19_channels(col_names)
    assert any(i.code == "SPIKENET2_CHANNEL_ALIAS_CONFLICT" for i in issues)

    from app.scientific.primitives.spikenet2_input import acquisition_reference_issue
    assert acquisition_reference_issue(SPIKENET2_MONO_19_CHANNELS).code == "SPIKENET2_CONFIRM_REFERENCE"
    assert acquisition_reference_issue([n + "-M1" for n in SPIKENET2_MONO_19_CHANNELS]) is None
    mixed = [n + ("-M1" if i % 2 else "-M2") for i, n in enumerate(SPIKENET2_MONO_19_CHANNELS)]
    mapping, issues = resolve_spikenet2_19_channels(mixed)
    assert mapping is None and issues[0].code == "SPIKENET2_REFERENCE_UNSUPPORTED"

    # Missing required channel
    miss_names = [c for c in SPIKENET2_MONO_19_CHANNELS if c not in {"Fp1", "O2"}]
    _, issues = resolve_spikenet2_19_channels(miss_names)
    missing_issue = next(i for i in issues if i.code == "SPIKENET2_MISSING_REQUIRED_CHANNELS")
    assert set(missing_issue.channels) == {"Fp1", "O2"}

    # Unknown unit
    bad_units = {name: "uV" for name in SPIKENET2_MONO_19_CHANNELS}
    _, issues = resolve_spikenet2_19_channels(SPIKENET2_MONO_19_CHANNELS, unit_by_channel=bad_units)
    assert any(i.code == "SPIKENET2_UNIT_UNKNOWN" for i in issues)

    # Bipolar-only / non-common-reference
    _, issues = resolve_spikenet2_19_channels(["Fp1-F7", "F7-T3"], is_common_reference=False, reference_kind="bipolar_only")
    assert any(i.code == "SPIKENET2_REFERENCE_UNSUPPORTED" for i in issues)


def test_volts_to_uv_montage_order_suppression_and_normalization():
    mono_uv = _synthetic_19ch_uv(seed=7, amplitude_uv=80.0)
    mono_v = mono_uv / 1e6
    converted = volts_to_microvolts_once(mono_v)
    np.testing.assert_allclose(converted, mono_uv, rtol=1e-12, atol=1e-12)

    with pytest.raises(ValueError):
        volts_to_microvolts_once(mono_v.astype(np.float32))

    combined = build_spikenet2_37_montage(converted)
    assert combined.shape == (37, 128)
    name_to_idx = {n: i for i, n in enumerate(SPIKENET2_MONO_19_CHANNELS)}
    for bi_idx, (pos, neg) in enumerate(SPIKENET2_BIPOLAR_18_PAIRS):
        np.testing.assert_allclose(combined[bi_idx], converted[name_to_idx[pos]] - converted[name_to_idx[neg]])
    expected_avg = converted - np.mean(converted, axis=0, keepdims=True)
    np.testing.assert_allclose(combined[18:], expected_avg)

    # Suppression boundaries: channel 0 > 2000 µV pp, channel 5 < 20 µV pp.
    art = _synthetic_19ch_uv(seed=9, amplitude_uv=60.0)
    art[0, 10] = 1500.0
    art[0, 11] = -1500.0
    art[5, :] = 10.0
    res = preprocess_spikenet2_window(art)
    assert res.is_valid and res.tensor_f32 is not None
    assert res.tensor_f32.dtype == np.float32 and res.tensor_f32.shape == (37, 128)
    assert len(res.suppressed_channel_indices) > 0
    assert res.suppressed_high_mask != 0
    assert res.suppressed_low_mask == 0 or (res.suppressed_low_mask & res.suppressed_high_mask) == 0
    assert (res.suppressed_low_mask | res.suppressed_high_mask).bit_count() == len(res.suppressed_channel_indices)
    for idx in res.suppressed_channel_indices:
        assert np.all(res.tensor_f32[idx] == 0.0)
        bit = 1 << idx
        assert bool((res.suppressed_low_mask | res.suppressed_high_mask) & bit)

    # All-flat window => all 37 channels suppressed => invalid window.
    flat_res = preprocess_spikenet2_window(np.zeros((19, 128), dtype=np.float64))
    assert not flat_res.is_valid and flat_res.invalid_reason == "all_channels_suppressed"
    assert flat_res.suppressed_low_mask.bit_count() == 37
    assert flat_res.suppressed_high_mask == 0

    # Non-finite input => invalid window.
    nan_win = _synthetic_19ch_uv()
    nan_win[2, 5] = np.nan
    nan_res = preprocess_spikenet2_window(nan_win)
    assert not nan_res.is_valid and nan_res.invalid_reason == "non_finite_input"


def test_global_128hz_grid_windows_align_across_full_and_chunked_scans():
    full = plan_spikenet2_grid_windows(0.0, 4.0, sfreq_hz=250.0, total_samples=1000, step_samples=32)
    chunk_a = plan_spikenet2_grid_windows(0.0, 2.5, sfreq_hz=250.0, total_samples=1000, step_samples=32)
    chunk_b = plan_spikenet2_grid_windows(1.5, 4.0, sfreq_hz=250.0, total_samples=1000, step_samples=32)
    assert len(full) == 13  # k=0..12 (grid end 32*12+128=512 -> 4.0 s)
    by_idx = {w.window_index: w for w in full}
    for w in (*chunk_a, *chunk_b):
        assert by_idx[w.window_index] == w

    # Non-integer bounds and short tail (< 1s) never pad.
    partial = plan_spikenet2_grid_windows(0.1, 2.2, sfreq_hz=1000.0, total_samples=2200, step_samples=32)
    assert all(w.start_s >= 0.1 and w.end_s <= 2.2 for w in partial)
    assert plan_spikenet2_grid_windows(0.0, 0.99, sfreq_hz=128.0, total_samples=127) == ()


def test_no_torch_imports_in_production_backend():
    offenders: list[str] = []
    for path in sorted((BACKEND_ROOT / "app").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "torch" or alias.name.startswith("torch."):
                        offenders.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "torch" or node.module.startswith("torch."):
                    offenders.append(f"{path.relative_to(BACKEND_ROOT)}:{node.lineno} from {node.module}")
    assert not offenders, "\n".join(offenders)

    code = (
        "import sys; "
        "import app.models.spikenet2_ied, app.scientific.primitives.spikenet2_input, app.scientific.primitives.spikenet2_runtime; "
        "assert 'torch' not in sys.modules and 'onnx' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], cwd=BACKEND_ROOT, check=True, timeout=90)


def test_asset_gate_blocks_missing_tampered_version_unapproved_and_startup_without_model(tmp_path, monkeypatch):
    reset_spikenet2_runtime_cache()
    empty_dir = tmp_path / "missing"
    status = inspect_spikenet2_model(empty_dir)
    assert not status.available and status.code == "SPIKENET2_MODEL_MISSING"

    monkeypatch.setenv("BRAIN_SPIKENET2_MODEL_DIR", str(empty_dir))
    assert resolve_spikenet2_model_dir() == empty_dir.resolve()
    assert not inspect_spikenet2_model().available

    # Tampered / version mismatch / unapproved manifest checks (synthetic placeholder file)
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    onnx_file = model_dir / "spikenet2_v1.onnx"
    onnx_file.write_bytes(b"not-a-real-onnx")
    import hashlib
    fake_sha = hashlib.sha256(onnx_file.read_bytes()).hexdigest()
    base_manifest = {
        "schema_version": "spikenet2-manifest-v1",
        "model_id": "test",
        "model_version": "1.0.0",
        "contract_version": SPIKENET2_CONTRACT_VERSION,
        "quality_rules_version": "spikenet2-quality-v1",
        "candidate_rules_version": "spikenet2-candidate-v1-uncalibrated",
        "source_repo": "local",
        "source_license": "CC BY-NC 4.0",
        "local_research_approved": True,
        "redistribution_allowed": False,
        "source_ckpt_filename": "new_weights.ckpt",
        "source_ckpt_sha256": "0" * 64,
        "onnx_filename": "spikenet2_v1.onnx",
        "onnx_sha256": fake_sha,
        "onnx_opset": 17,
        "input_name": "eeg_37x128",
        "output_name": "ied_score",
        "input_shape": ["batch", 37, 128],
        "output_shape": ["batch", 1],
        "sfreq_hz": 128,
        "window_samples": 128,
        "default_step_samples": 32,
        "output_is_sigmoid": True,
        "equivalence_verified": True,
        "equivalence_max_abs_diff": 1e-6,
        "equivalence_tolerance": 1e-5,
        "self_test_seed": 20261228,
        "self_test_expected_score": 0.5,
        "conversion_environment": {},
    }
    SpikeNet2ModelManifest.model_validate(base_manifest)

    # Wrong contract version
    m_ver = {**base_manifest, "contract_version": "wrong-v99"}
    (model_dir / "manifest.json").write_text(json.dumps(m_ver), encoding="utf-8")
    assert inspect_spikenet2_model(model_dir).code == "SPIKENET2_CONTRACT_VERSION_MISMATCH"

    # Unapproved research flag
    m_lic = {**base_manifest, "local_research_approved": False}
    (model_dir / "manifest.json").write_text(json.dumps(m_lic), encoding="utf-8")
    assert inspect_spikenet2_model(model_dir).code == "SPIKENET2_RESEARCH_APPROVAL_REQUIRED"

    # Hash mismatch
    m_hash = {**base_manifest, "onnx_sha256": "f" * 64}
    (model_dir / "manifest.json").write_text(json.dumps(m_hash), encoding="utf-8")
    assert inspect_spikenet2_model(model_dir).code == "SPIKENET2_ASSET_HASH_MISMATCH"

    # Self-test failure on invalid ONNX bytes
    (model_dir / "manifest.json").write_text(json.dumps(base_manifest), encoding="utf-8")
    assert inspect_spikenet2_model(model_dir).code == "SPIKENET2_SELF_TEST_FAILED"


def test_local_exported_onnx_runtime_equivalence_and_reuse():
    model_dir = REPO_ROOT / "storage" / "models" / "spikenet2"
    baseline_path = REPO_ROOT / ".artifacts" / "spikenet2-repro" / "reference_baseline.npz"
    if not (model_dir / "manifest.json").is_file():
        pytest.skip("Local externalized SpikeNet2 ONNX asset not present on this machine.")

    reset_spikenet2_runtime_cache()
    engine_a = SpikeNet2OnnxEngine(model_dir)
    engine_b = SpikeNet2OnnxEngine(model_dir)
    assert engine_a.status.available and engine_a.status.self_test_passed
    assert engine_a._session is engine_b._session  # repeated initialization reuses session

    if baseline_path.is_file():
        data = np.load(baseline_path)
        for key in sorted(data.files):
            if not key.endswith("_input"):
                continue
            prefix = key[: -len("_input")]
            pt_scores = data[f"{prefix}_pt_score"][:, 0]
            ort_scores = engine_a.predict_batch(data[key])
            max_diff = float(np.max(np.abs(pt_scores - ort_scores)))
            assert max_diff <= 1e-5, f"Production ORT drift on {prefix}: {max_diff}"


def test_sleep_intersection_tracks_stage_revision_and_gaps():
    from app.models.spikenet2_ied import IedSleepEpoch
    from app.scientific.primitives.spikenet2_events import SpikeNet2ScoredWindow, sleep_distribution
    windows = [SpikeNet2ScoredWindow(i, x, x + 1, i * 128, i * 128 + 128, 0.8, True)
               for i, x in enumerate((0, 0.5, 3))]
    epochs = [IedSleepEpoch(stage="N2", start_s=0, end_s=1),
              IedSleepEpoch(stage="R", start_s=1, end_s=2)]
    events = [{"representative_time_s": 1.0, "review_status": "confirmed"}]
    def rows():
        return {r["stage"]: r for r in sleep_distribution(windows, 36, events, epochs)}
    result = rows()
    assert result["R"]["confirmed_per_min"] == 120 and result["N2"]["candidates"] == 0
    assert result["unknown"]["coverage_s"] == 1 and result["W"]["confirmed_per_min"] is None
    epochs[1].stage = "W"
    assert rows()["W"]["confirmed"] == 1
