"""Independent numerical, frame-grid, ICA-decision, cache, and cancellation checks."""

from __future__ import annotations

import base64
from concurrent.futures import CancelledError
import hashlib
import json
import math
import re
import shutil
from pathlib import Path
import threading
from typing import Any

import numpy as np

from app.models.source_localization import SourceLocalizationRequest, SourceLocalizationResponse
from app.scientific.contracts.artifact_removal import ArtifactRemovalSpec, IcaReviewError
from app.scientific.contracts.preprocessing import ArtifactRejectionSpec
from app.scientific.primitives import EXPECTED_TOTAL_VERTICES, SourceLocalizationUnavailableError
from app.scientific.primitives.source_forward_inverse import _solve_template_sloreta_unchecked
from app.services.analysis import source_localization_service as svc_mod
from app.scientific.contracts.source_bands import resolve_frequency_band
from app.scientific.primitives import build_padded_valid_mask, build_window_artifact_mask, compute_band_quality_policy
from app.services.analysis.source_localization_sampling import (
    compute_resampling_ratio,
    resample_clean_runs_and_sample_slots,
    validate_and_slice_window,
)
from app.services.preprocessing.ica_review_decision import validate_ica_application_decision

_CHUNK_SAMPLES = 128


def decode_f32(b64: str) -> np.ndarray:
    arr = np.frombuffer(base64.b64decode(b64), dtype="<f4")
    if arr.shape != (EXPECTED_TOTAL_VERTICES,):
        raise ValueError(f"Expected {EXPECTED_TOTAL_VERTICES} float32 vertices, got {arr.shape}.")
    return arr


def stage_reviewed_models(source: Path | None, storage: Path, recording_id: str) -> set[str]:
    """Copy existing decisions and matching models to an isolated recording store."""
    if source is None:
        return set()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", recording_id):
        raise ValueError("Invalid verification recording ID")
    folder = source / recording_id if (source / recording_id).is_dir() else source
    target = storage / ".ica-review-models" / recording_id
    staged = set()
    for decision in folder.glob("*.decision.json"):
        fp = decision.name.removesuffix(".decision.json")
        if not re.fullmatch(r"[a-f0-9]{24}", fp):
            continue
        excluded, _ = load_human_ica_decision(folder, recording_id, fp)
        if excluded is None:
            continue
        meta, fif = folder / f"{fp}.meta.json", folder / f"{fp}-ica.fif"
        if not meta.is_file() or not fif.is_file():
            continue
        model = json.loads(meta.read_text(encoding="utf-8"))
        if model.get("fingerprint") != fp or model.get("fif_sha256") != hashlib.sha256(fif.read_bytes()).hexdigest():
            continue
        target.mkdir(parents=True, exist_ok=True)
        for path in (meta, fif, decision):
            shutil.copyfile(path, target / path.name)
        staged.add(fp)
    return staged


def load_human_ica_decision(
    decision_dir: Path | None,
    recording_id: str,
    expected_fingerprint: str,
) -> tuple[list[int], str] | tuple[None, str]:
    """Load an existing human-confirmed .decision.json file without ever auto-confirming."""
    if decision_dir is None or not decision_dir.is_dir():
        return None, f"ICA_HUMAN_REVIEW_DECISION_MISSING: 未提供或不存在人工 ICA 审查目录（fingerprint={expected_fingerprint}）。"

    candidates = [
        decision_dir / f"{expected_fingerprint}.decision.json",
        decision_dir / recording_id / f"{expected_fingerprint}.decision.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            return None, f"ICA_DECISION_READ_ERROR: {path.name}: {exc}"
        if not isinstance(record, dict) or record.get("recording_id") != recording_id:
            return None, "ICA_DECISION_RECORDING_MISMATCH"
        if record.get("ica_fit_fingerprint") != expected_fingerprint:
            return None, f"ICA_DECISION_FINGERPRINT_MISMATCH: {path.name}"
        if not record.get("confirmed_at"):
            return None, f"ICA_DECISION_NOT_CONFIRMED: {path.name} 缺少 confirmed_at 人工确认时间戳。"
        excluded = record.get("user_excluded_components")
        components = record.get("component_decisions")
        if (record.get("schema_version") != 1 or not isinstance(excluded, list)
                or not isinstance(components, list) or not components
                or any(type(i) is not int or not 0 <= i < len(components) for i in excluded)
                or any(not isinstance(c, dict) or c.get("component_index") != i
                       or c.get("user_excluded") is not (i in excluded) for i, c in enumerate(components))):
            return None, "ICA_DECISION_COMPONENT_MISMATCH"
        spec = ArtifactRemovalSpec(
            method="ica_infomax",
            ica_exclude_components=tuple(excluded),
            ica_fit_fingerprint=expected_fingerprint,
        )
        validate_ica_application_decision(recording_id, spec, record)
        digest = hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
        return excluded, digest

    return None, f"ICA_HUMAN_REVIEW_DECISION_MISSING: 未找到指纹 {expected_fingerprint} 的人工确认文件。"


def verify_scenario_numerics(
    response: SourceLocalizationResponse,
    prepared: Any,
    kept_indices: list[int],
    kept_names: list[str],
    art_spec: ArtifactRejectionSpec,
    request: SourceLocalizationRequest,
    asset_dir: Path,
) -> dict[str, Any]:
    """Independently verify RMS/Mean values, clean masks, duration gates, and frame timing."""
    assert response.available and response.provenance is not None
    prov = response.provenance
    assert "dimensionless" in prov.unit and "dimensionless" in prov.summary_unit
    for forbidden in ("µV", "uV", "A²m²", "pA·m"):
        assert forbidden not in prov.summary_unit

    rms_arr = decode_f32(response.summary_rms_values_f32_b64 or "")
    mean_arr = decode_f32(response.summary_mean_values_f32_b64 or "")
    assert np.all(np.isfinite(rms_arr)) and np.all(rms_arr >= 0.0)
    assert np.all(np.isfinite(mean_arr)) and np.all(mean_arr >= 0.0)
    assert np.all(rms_arr >= mean_arr - 1e-6), "RMS must be >= Mean everywhere within float32 tol."

    orig_sfreq = float(prepared.sfreq)
    total_samples = int(prepared.data.shape[0])
    s_idx, e_idx, a_start, a_end = validate_and_slice_window(total_samples, orig_sfreq, request.start_s, request.end_s)
    up, down, eff_sfreq, resampled = compute_resampling_ratio(orig_sfreq, request.target_sfreq_hz, request.high_hz)
    sub_data = np.asarray(prepared.data[s_idx:e_idx, kept_indices], dtype=np.float64)
    finite_mask = np.all(np.isfinite(sub_data), axis=1)
    art_intervals = getattr(prepared, "artifact_intervals", ()) or ()
    art_mask = build_window_artifact_mask(art_intervals, kept_names, s_idx, len(sub_data))
    valid_mask = finite_mask & (~art_mask if art_spec.policy == "reject" else True)

    band = resolve_frequency_band(request.frequency_band, request.low_hz, request.high_hz)
    policy = compute_band_quality_policy(band, request.notch_hz)
    padded_mask, pad_start, _ = build_padded_valid_mask(
        prepared.data, kept_indices, art_intervals, kept_names,
        art_spec.policy == "reject", s_idx, e_idx, total_samples,
        orig_sfreq=orig_sfreq, edge_trim_s=policy.edge_trim_s, min_clean_run_s=policy.min_clean_run_s,
    )
    sampled = resample_clean_runs_and_sample_slots(
        sub_data, valid_mask, start_sample=s_idx, end_sample=e_idx,
        orig_sfreq=orig_sfreq, actual_start_s=a_start, actual_end_s=a_end,
        max_time_points=request.max_time_points, up=up, down=down,
        resampling_applied=resampled, edge_trim_s=policy.edge_trim_s,
        min_clean_run_s=policy.min_clean_run_s, padded_valid_mask=padded_mask,
        pad_start=pad_start, total_samples=total_samples,
    )

    assert prov.clean_sample_ratio >= 0.20 - 1e-9
    assert prov.effective_sample_ratio >= 0.20 - 1e-9
    assert prov.effective_clean_duration_s >= policy.min_effective_clean_duration_s - 1e-6

    total_sum = np.zeros(EXPECTED_TOTAL_VERTICES, dtype=np.float64)
    total_sq = np.zeros(EXPECTED_TOTAL_VERTICES, dtype=np.float64)
    total_n = 0
    for run in sampled.clean_runs:
        for off in range(0, len(run), _CHUNK_SAMPLES):
            chunk = run[off : off + _CHUNK_SAMPLES]
            res = _solve_template_sloreta_unchecked(
                chunk, eff_sfreq, kept_names, asset_dir=asset_dir, snr=request.snr
            )
            total_sum += np.sum(res.scores, axis=1, dtype=np.float64)
            total_sq += np.sum(np.square(res.scores, dtype=np.float64), axis=1, dtype=np.float64)
            total_n += len(chunk)

    assert total_n == prov.summary_sample_count
    ind_mean = total_sum / total_n
    ind_rms = np.sqrt(total_sq / total_n)
    np.testing.assert_allclose(mean_arr, ind_mean, rtol=1e-5, atol=1e-5)
    np.testing.assert_allclose(rms_arr, ind_rms, rtol=1e-5, atol=1e-5)

    max_err_mean = float(np.max(np.abs(mean_arr.astype(np.float64) - ind_mean)))
    max_err_rms = float(np.max(np.abs(rms_arr.astype(np.float64) - ind_rms)))

    max_frame_grid_err_s = 0.0
    for f, slot in zip(response.frames, sampled.slots, strict=True):
        assert f.available == slot.available
        if not f.available:
            assert f.reason and f.values_f32_b64 is None and f.peak_value is None
            continue
        assert f.actual_time_s is not None and slot.actual_time_s is not None
        grid_err = abs(f.actual_time_s - slot.actual_time_s)
        max_frame_grid_err_s = max(max_frame_grid_err_s, grid_err)
        assert grid_err <= 1e-6
        assert f.sample_index == slot.sample_index

    effective = np.zeros_like(valid_mask)
    for left, right in sampled.clean_intervals:
        effective[left - s_idx:right - s_idx] = True
    assert not np.any(effective & ~valid_mask)
    assert abs(effective.mean() - prov.effective_sample_ratio) < 1e-8
    assert abs(valid_mask.mean() - prov.clean_sample_ratio) < 1e-8
    assert abs(effective.sum() / orig_sfreq - prov.effective_clean_duration_s) <= 0.000051
    mask_sha = hashlib.sha256(np.packbits(effective).tobytes()).hexdigest()
    return {
        "max_abs_err_mean": max_err_mean,
        "max_abs_err_rms": max_err_rms,
        "max_frame_grid_err_s": max_frame_grid_err_s,
        "effective_mask_sha256": mask_sha,
        "clean_run_sample_counts": [int(len(r)) for r in sampled.clean_runs],
    }


def run_ica_negative_gate_checks(
    recordings: Any,
    offline_prep: Any,
    service: Any,
    rec: Any,
    ref_chs: list[str],
    avg_chs: list[str],
    ref_fp: str,
) -> dict[str, str]:
    """Verify unconfirmed, cross-reference, and stale ICA decisions are rejected with 409/error."""
    results: dict[str, str] = {}
    # 1. Unconfirmed ICA blocked
    try:
        service.analyze(
            rec.id,
            SourceLocalizationRequest(
                start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF",
                channel_names=ref_chs, frequency_band="alpha",
                preprocessing={"artifact_removal": {"enabled": True, "method": "ica_infomax", "ica_exclude_components": [0]}},
            ),
        )
        raise AssertionError("Unconfirmed ICA should have failed.")
    except (SourceLocalizationUnavailableError, IcaReviewError) as exc:
        assert exc.code == "ICA_REVIEW_REQUIRED", exc.code
        results["unconfirmed_ica"] = exc.code

    saved = offline_prep.ica_review_cache.get_review_decision(rec.id, ref_fp)
    if saved is None:
        results["cross_reference_ica"] = results["stale_component_ica"] = "BLOCKED_NO_REVIEW"
        return results
    selected = saved["user_excluded_components"]

    # 2. Cross-reference (REF fingerprint submitted under AVG) blocked
    try:
        service.analyze(
            rec.id,
            SourceLocalizationRequest(
                start_s=10.0, end_s=30.0, montage_id="trial-avg", selected_reference="AVG",
                channel_names=avg_chs, frequency_band="alpha",
                preprocessing={"artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0}, "artifact_removal": {
                    "enabled": True, "method": "ica_infomax",
                    "ica_exclude_components": selected, "ica_fit_fingerprint": ref_fp,
                }},
            ),
        )
        raise AssertionError("Cross-reference ICA should have failed.")
    except (SourceLocalizationUnavailableError, IcaReviewError) as exc:
        assert exc.code == "ICA_FIT_FINGERPRINT_MISMATCH", exc.code
        results["cross_reference_ica"] = exc.code

    # 3. Stale/modified component selection after saved decision rejected
    try:
        service.analyze(
            rec.id,
            SourceLocalizationRequest(
                start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF",
                channel_names=ref_chs, frequency_band="alpha",
                preprocessing={"artifact_removal": {
                    "enabled": True, "method": "ica_infomax",
                    "ica_exclude_components": [1] if selected == [0] else [0], "ica_fit_fingerprint": ref_fp,
                }},
            ),
        )
        raise AssertionError("Mismatched ICA excluded components should have failed.")
    except (SourceLocalizationUnavailableError, IcaReviewError) as exc:
        assert exc.code == "ICA_REVIEW_DECISION_MISMATCH", exc.code
        results["stale_component_ica"] = exc.code
    return results


def run_cache_and_cancel_checks(
    service: Any,
    rec_id: str,
    req_a01: SourceLocalizationRequest,
    req_alt_band: SourceLocalizationRequest,
    req_alt_ref: SourceLocalizationRequest,
    req_alt_window: SourceLocalizationRequest,
) -> dict[str, Any]:
    """Prove cache hit invokes 0 solver calls, param changes miss cache, and cancel does not pollute cache."""
    service.invalidate_recording(rec_id)
    orig_solve = svc_mod.solve_template_sloreta
    calls = {"count": 0}

    def _counting_solve(*args, **kwargs):
        calls["count"] += 1
        return orig_solve(*args, **kwargs)

    svc_mod.solve_template_sloreta = _counting_solve
    try:
        calls["count"] = 0
        r_warm = service.analyze(rec_id, req_a01)
        warm_solver_calls = calls["count"]
        assert warm_solver_calls >= 1

        calls["count"] = 0
        r_replay = service.analyze(rec_id, req_a01)
        replay_solver_calls = calls["count"]
        assert replay_solver_calls == 0, f"Expected 0 solver calls on cache hit, got {replay_solver_calls}"
        np.testing.assert_array_equal(
            decode_f32(r_warm.summary_rms_values_f32_b64 or ""),
            decode_f32(r_replay.summary_rms_values_f32_b64 or ""),
        )

        calls["count"] = 0
        r_band = service.analyze(rec_id, req_alt_band)
        band_solver_calls = calls["count"]
        assert band_solver_calls >= 1 and r_band.provenance.frequency_band_id != r_a01_band(req_a01)

        calls["count"] = 0
        r_ref = service.analyze(rec_id, req_alt_ref)
        ref_solver_calls = calls["count"]
        assert ref_solver_calls >= 1 and r_ref.provenance.selected_recording_reference != req_a01.selected_reference

        calls["count"] = 0
        r_win = service.analyze(rec_id, req_alt_window)
        win_solver_calls = calls["count"]
        assert win_solver_calls >= 1 and r_win.start_s != req_a01.start_s

        # Mid-solve cancellation must NOT populate cache
        service.invalidate_recording(rec_id)
        entered = threading.Event()
        release = threading.Event()
        cancelled_flag = False

        def _barrier_solve(*args, **kwargs):
            entered.set()
            release.wait(timeout=5.0)
            return orig_solve(*args, **kwargs)

        svc_mod.solve_template_sloreta = _barrier_solve
        exc_holder: list[BaseException] = []

        def _run_cancel():
            try:
                service.analyze(
                    rec_id, req_a01, request_id="cancel-check",
                    check_cancelled=lambda: (_ for _ in ()).throw(CancelledError()) if cancelled_flag else None,
                )
            except BaseException as exc:
                exc_holder.append(exc)

        t = threading.Thread(target=_run_cancel)
        t.start()
        assert entered.wait(timeout=5.0)
        cancelled_flag = True
        release.set()
        t.join(timeout=5.0)
        assert exc_holder and isinstance(exc_holder[0], CancelledError)
        assert service.invalidate_recording(rec_id) == 0
    finally:
        svc_mod.solve_template_sloreta = orig_solve

    return {
        "warm_solver_calls": warm_solver_calls,
        "cache_replay_solver_calls": replay_solver_calls,
        "band_change_solver_calls": band_solver_calls,
        "ref_change_solver_calls": ref_solver_calls,
        "window_change_solver_calls": win_solver_calls,
        "cancel_cache_entries_left": 0,
    }


def r_a01_band(req: SourceLocalizationRequest) -> str:
    return str(req.frequency_band or "alpha")
