"""Repeatable 28-scenario real-EDF verification runner for band-resolved template sLORETA."""

from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
from typing import Any

import mne
import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models.source_localization import SourceLocalizationRequest
from app.scientific.contracts.preprocessing import ArtifactRejectionSpec, OfflinePreprocessingSpec, ScientificFilterSpec
from app.scientific.primitives.source_forward_inverse import _solve_template_sloreta_unchecked
from app.scientific.primitives.source_localization_gate import inspect_offline_source_model_assets
from app.services.analysis.montage_formula_validation import resolve_ordered_template_channels
from app.services.analysis.source_localization_service import SourceLocalizationService
from app.services.preprocessing.artifact_inspection import inspect_recording_ica_components
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService
from scripts.band_source_verification_checks import (
    decode_f32,
    load_human_ica_decision,
    stage_reviewed_models,
    run_cache_and_cancel_checks,
    run_ica_negative_gate_checks,
    verify_scenario_numerics,
)
from scripts.band_source_verification_schema import (
    MATRIX_SCENARIOS,
    ScenarioSpec,
    compute_bundle_verdict,
    validate_verification_bundle,
    write_bundle_artifacts,
)
from scripts.run_source_localization_real_trial import (
    ASSET_DIR,
    DEFAULT_EDF,
    _import_with_snapshots,
    _inspect_edf_metadata,
    _sha256_file,
)


def _git_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


@lru_cache(maxsize=1)
def _source_geometry(asset_dir: Path):
    src = mne.read_source_spaces(str(asset_dir / "fsaverage-src.fif"), verbose="ERROR")
    hemispheres = [hemi["rr"][hemi["vertno"]] * 1000.0 for hemi in src]
    return hemispheres


def _verify_peak(result, prefix, hemispheres):
    hemi = getattr(result, prefix + "peak_hemi")
    index = getattr(result, prefix + "peak_vertex_index")
    assert hemi in ("lh", "rh") and index is not None
    vertices = hemispheres[0 if hemi == "lh" else 1]
    assert 0 <= index < len(vertices)
    values = decode_f32(getattr(result, ("summary_" + prefix if prefix else "") + "values_f32_b64"))
    global_index = index + (len(hemispheres[0]) if hemi == "rh" else 0)
    assert values[global_index] == np.max(values)
    np.testing.assert_allclose(values[global_index], getattr(result, prefix + "peak_value"), rtol=1e-6)
    np.testing.assert_allclose(vertices[index], getattr(result, prefix + "peak_position_mm"), rtol=0, atol=1e-5)


def _run_one_scenario(
    spec: ScenarioSpec,
    *,
    svc: SourceLocalizationService,
    recs: RecordingService,
    prep: OfflineScientificPreprocessingService,
    rec: Any,
    eeg_ref: list[str],
    eeg_avg: list[str],
    ica_decision_dir: Path | None,
    asset_dir: Path,
    ica_fp_cache: dict[str, str],
    reviewed: set[str],
) -> dict[str, Any]:
    mid = "trial-ref" if spec.reference == "REF" else "trial-avg"
    chs = eeg_ref if spec.reference == "REF" else eeg_avg
    art_spec = ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=120.0) if spec.preprocessing_enabled else ArtifactRejectionSpec(policy="none")
    prep_payload: dict[str, Any] = {}

    if spec.preprocessing_enabled:
        if mid not in ica_fp_cache:
            ica_fp_cache[mid] = inspect_recording_ica_components(
                recs, rec, low_hz=1.0, high_hz=50.0, notch_hz=50.0,
                artifact_rejection_spec=art_spec, offline_preprocessing=prep, montage_id=mid,
            )["ica_fit_fingerprint"]
        fp = ica_fp_cache[mid]
        excluded, decision_or_reason = load_human_ica_decision(ica_decision_dir, rec.id, fp)
        if excluded is not None and fp not in reviewed:
            excluded, decision_or_reason = None, "ICA_REVIEWED_MODEL_MISSING_OR_INVALID"
        if excluded is None:
            return {
                "scenario_id": spec.scenario_id, "band_id": spec.band_id, "low_hz": spec.low_hz, "high_hz": spec.high_hz,
                "reference": spec.reference, "preprocessing_enabled": True, "status": "BLOCKED",
                "reason": decision_or_reason, "ica_fit_fingerprint": fp,
            }
        prep_payload = {
            "artifact_rejection": {"policy": "reject", "peak_to_peak_uv": 120.0},
            "artifact_removal": {"enabled": True, "method": "ica_infomax", "ica_exclude_components": excluded, "ica_fit_fingerprint": fp},
        }

    req = SourceLocalizationRequest(
        start_s=10.0, end_s=30.0, montage_id=mid, selected_reference=spec.reference,
        channel_names=chs, frequency_band=spec.band_id, low_hz=spec.low_hz, high_hz=spec.high_hz,
        notch_hz=50.0, max_time_points=12, target_sfreq_hz=250.0, snr=3.0, summary_mode="rms",
        preprocessing=prep_payload,
    )
    t0 = time.perf_counter()
    resp = svc.analyze(rec.id, req)
    first_ms = (time.perf_counter() - t0) * 1000.0

    t1 = time.perf_counter()
    resp_cached = svc.analyze(rec.id, req)
    cache_ms = (time.perf_counter() - t1) * 1000.0
    np.testing.assert_array_equal(decode_f32(resp.summary_rms_values_f32_b64 or ""), decode_f32(resp_cached.summary_rms_values_f32_b64 or ""))

    np.testing.assert_array_equal(decode_f32(resp.summary_mean_values_f32_b64 or ""), decode_f32(resp_cached.summary_mean_values_f32_b64 or ""))
    target_rec = recs.select_analysis_montage(rec, mid)
    bad_spec, _, rem_spec = req.preprocessing.to_specs()
    filters = ScientificFilterSpec(req.low_hz, req.high_hz, req.notch_hz, scope="contiguous_clean_segments")
    prepared = prep.prepare_continuous(
        target_rec,
        preprocessing_spec=OfflinePreprocessingSpec(filter_spec=filters, bad_channels=bad_spec, artifact_rejection=art_spec, artifact_removal=rem_spec),
        low_hz=req.low_hz, high_hz=req.high_hz, notch_hz=req.notch_hz,
        artifact_rejection_spec=art_spec if art_spec.is_active else None,
        artifact_removal_spec=rem_spec if rem_spec.is_active else None,
    )
    kept_idx, kept_names, _, excluded_chs, _, _, _ = resolve_ordered_template_channels(
        recs, target_rec, list(prepared.channel_names), list(req.channel_names), req.selected_reference
    )
    num = verify_scenario_numerics(resp, prepared, kept_idx, kept_names, art_spec, req, asset_dir)
    geometry = _source_geometry(asset_dir)
    for mode in ("rms", "mean"):
        _verify_peak(resp, mode + "_", geometry)
    for frame in resp.frames:
        if frame.available:
            _verify_peak(frame, "", geometry)
    p = resp.provenance
    assert p is not None
    if spec.preprocessing_enabled:
        assert p.ica_applied and p.ica_review_model_fingerprint == fp
        assert p.ica_decision_digest == decision_or_reason
    return {
        "scenario_id": spec.scenario_id, "band_id": spec.band_id, "low_hz": spec.low_hz, "high_hz": spec.high_hz,
        "reference": spec.reference, "preprocessing_enabled": spec.preprocessing_enabled, "status": "PASS", "reason": "",
        "effective_channels": list(p.effective_channels), "excluded_channels": list(excluded_chs),
        "selected_recording_reference": p.selected_recording_reference, "effective_solver_reference": p.effective_solver_reference,
        "clean_sample_ratio": p.clean_sample_ratio, "effective_sample_ratio": p.effective_sample_ratio,
        "effective_clean_duration_s": p.effective_clean_duration_s, "summary_sample_count": p.summary_sample_count,
        "rms_peak_hemi": resp.rms_peak_hemi, "rms_peak_vertex_index": resp.rms_peak_vertex_index,
        "rms_peak_position_mm": resp.rms_peak_position_mm, "rms_peak_value": resp.rms_peak_value,
        "mean_peak_hemi": resp.mean_peak_hemi, "mean_peak_vertex_index": resp.mean_peak_vertex_index,
        "mean_peak_value": resp.mean_peak_value, "mean_peak_position_mm": resp.mean_peak_position_mm,
        "ica_applied": p.ica_applied, "ica_fit_fingerprint": p.ica_review_model_fingerprint, "ica_decision_digest": p.ica_decision_digest,
        "first_solve_ms": round(first_ms, 2), "cache_hit_ms": round(cache_ms, 2), **num,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 28-scenario band source localization verification.")
    parser.add_argument("--edf", type=Path, default=DEFAULT_EDF)
    parser.add_argument("--output-dir", type=Path, default=Path(tempfile.gettempdir()) / "band-source-verification")
    parser.add_argument("--scenarios", type=str, default="all")
    parser.add_argument("--ica-decision-dir", type=Path, default=None)
    parser.add_argument("--with-checks", action="store_true")
    parser.add_argument("--recording-id", help="Original catalog ID bound to ICA; defaults to stored EDF stem")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Verification requires Python assertions enabled")

    edf_path = args.edf.resolve()
    sha_before = _sha256_file(edf_path)
    orig_sfreq, labels, _ = _inspect_edf_metadata(edf_path)
    gate = inspect_offline_source_model_assets(ASSET_DIR)
    assert gate["available"], gate

    selected_ids = None if args.scenarios.strip().lower() == "all" else {s.strip().upper() for s in args.scenarios.split(",") if s.strip()}
    specs = [s for s in MATRIX_SCENARIOS if selected_ids is None or s.scenario_id in selected_ids]

    if not specs or (selected_ids is not None and len(specs) != len(selected_ids)):
        parser.error("Unknown or empty scenario selection")
    tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    td = Path(tmp.name)
    recs = RecordingService(storage_dir=td / "st", database_path=td / "db.sqlite3")
    prep = OfflineScientificPreprocessingService.for_recordings(recs)
    svc = SourceLocalizationService(recs, prep, asset_dir=ASSET_DIR)
    original_id = args.recording_id or edf_path.stem
    rec = _import_with_snapshots(recs, edf_path.name, edf_path.read_bytes(), labels, verification_id=original_id)
    decisions = args.ica_decision_dir or edf_path.parent / ".ica-review-models"
    staged = stage_reviewed_models(decisions, recs.storage_dir, rec.id)
    reviewed = {fp for fp in staged if prep.ica_review_cache.get(fp, recording_id=rec.id) is not None}
    eeg_ref = [f"{c}-REF" for c, t in zip(labels, rec.channel_types) if t.casefold() == "eeg"]
    eeg_avg = [f"{c}-AVG" for c, t in zip(labels, rec.channel_types) if t.casefold() == "eeg"]

    ica_fp_cache: dict[str, str] = {}
    rows = []
    for s in specs:
        try:
            row = _run_one_scenario(
                s, svc=svc, recs=recs, prep=prep, rec=rec, eeg_ref=eeg_ref, eeg_avg=eeg_avg,
                ica_decision_dir=decisions, asset_dir=ASSET_DIR, ica_fp_cache=ica_fp_cache, reviewed=reviewed,
            )
        except Exception as exc:
            import traceback
            where = traceback.extract_tb(exc.__traceback__)[-1]
            row = {**vars(s), "status": "FAIL", "reason": f"{type(exc).__name__} at {where.name}:{where.lineno}"}
        rows.append(row)
        print(s.scenario_id, row["status"], row["reason"], flush=True)

    extra: dict[str, Any] = {}
    checks_passed = None
    if args.with_checks and selected_ids is None and not any(r["status"] == "FAIL" for r in rows):
        checks_passed = True
        by_id = {r["scenario_id"]: r for r in rows}
        ref_avg_pairs = []
        for prefix, band_id, low_hz, high_hz in (("B", "broadband", 1.0, 40.0), ("D", "delta", 1.0, 4.0), ("T", "theta", 4.0, 8.0), ("A", "alpha", 8.0, 13.0), ("E", "beta", 13.0, 30.0), ("G", "low_gamma", 30.0, 40.0), ("C", "custom", 9.0, 12.0)):
            r_ref = svc.analyze(rec.id, SourceLocalizationRequest(start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF", channel_names=eeg_ref, frequency_band=band_id, low_hz=low_hz, high_hz=high_hz))
            r_avg = svc.analyze(rec.id, SourceLocalizationRequest(start_s=10.0, end_s=30.0, montage_id="trial-avg", selected_reference="AVG", channel_names=eeg_avg, frequency_band=band_id, low_hz=low_hz, high_hz=high_hz))
            diff = float(np.max(np.abs(decode_f32(r_ref.summary_rms_values_f32_b64 or "") - decode_f32(r_avg.summary_rms_values_f32_b64 or ""))))
            assert diff <= 1e-4, f"{band_id} REF-vs-AVG diff {diff} > 1e-4"
            assert by_id[f"{prefix}01"]["effective_mask_sha256"] == by_id[f"{prefix}03"]["effective_mask_sha256"]
            ref_avg_pairs.append({"band_id": band_id, "rms_max_abs_diff": diff, "mask_equal": True})

        a01_frames = []
        baseline = svc.analyze(rec.id, SourceLocalizationRequest(
            start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF",
            channel_names=eeg_ref, frequency_band="alpha", max_time_points=12))
        ref_rms = decode_f32(baseline.summary_rms_values_f32_b64 or "")
        ref_mean = decode_f32(baseline.summary_mean_values_f32_b64 or "")
        for n_f in (1, 5, 12, 25):
            rf = svc.analyze(rec.id, SourceLocalizationRequest(start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF", channel_names=eeg_ref, frequency_band="alpha", max_time_points=n_f))
            fd = float(np.max(np.abs(decode_f32(rf.summary_rms_values_f32_b64 or "") - ref_rms)))
            np.testing.assert_array_equal(decode_f32(rf.summary_mean_values_f32_b64 or ""), ref_mean)
            assert fd == 0.0
            a01_frames.append({"max_time_points": n_f, "rms_max_abs_diff_vs_12": fd})

        cache_cancel = run_cache_and_cancel_checks(
            svc, rec.id,
            SourceLocalizationRequest(start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF", channel_names=eeg_ref, frequency_band="alpha"),
            SourceLocalizationRequest(start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF", channel_names=eeg_ref, frequency_band="beta"),
            SourceLocalizationRequest(start_s=10.0, end_s=30.0, montage_id="trial-avg", selected_reference="AVG", channel_names=eeg_avg, frequency_band="alpha"),
            SourceLocalizationRequest(start_s=12.0, end_s=32.0, montage_id="trial-ref", selected_reference="REF", channel_names=eeg_ref, frequency_band="alpha"),
        )
        # Never synthesize approvals for the negative gates.
        ref_fp_trial = ica_fp_cache.get("trial-ref") or inspect_recording_ica_components(recs, rec, low_hz=1.0, high_hz=50.0, notch_hz=50.0, artifact_rejection_spec=ArtifactRejectionSpec(policy="reject", peak_to_peak_uv=120.0), offline_preprocessing=prep, montage_id="trial-ref")["ica_fit_fingerprint"]
        ica_neg = run_ica_negative_gate_checks(recs, prep, svc, rec, eeg_ref, eeg_avg, ref_fp_trial)
        if "BLOCKED_NO_REVIEW" in ica_neg.values():
            checks_passed = None
        extra = {"ref_avg_equivalence": ref_avg_pairs, "a01_frame_invariance": a01_frames, "cache_and_cancel": cache_cancel, "ica_negative_gates": ica_neg}

    sha_after = _sha256_file(edf_path)
    verdict = compute_bundle_verdict(rows, checks_passed=checks_passed, desktop_visual_verified=False, edf_hash_intact=(sha_before == sha_after)) if selected_ids is None else "PARTIAL"
    bundle = {"edf_sha256_before": sha_before, "edf_sha256_after": sha_after, "checks_passed": checks_passed, "desktop_visual_verified": False, "verdict": verdict, "rows": rows, "checks": extra}
    manifest = {
        "git_head": _git_head(), "os": platform.platform(), "python_version": platform.python_version(),
        "mne_version": mne.__version__, "uv_lock_sha256": _sha256_file(BACKEND_ROOT / "uv.lock"),
        "source_model_manifest_sha256": _sha256_file(ASSET_DIR / "manifest.json"),
        "orig_sfreq_hz": orig_sfreq, "raw_channel_count": len(labels), "gate": gate,
    }
    if selected_ids is None:
        errs = validate_verification_bundle(bundle)
        if errs:
            bundle["errors"] = errs
            bundle["verdict"] = verdict = "FAIL"
    write_bundle_artifacts(args.output_dir, bundle, manifest)
    print(f"VERDICT={verdict} PASS={sum(r['status']=='PASS' for r in rows)} FAIL={sum(r['status']=='FAIL' for r in rows)} BLOCKED={sum(r['status']=='BLOCKED' for r in rows)}")
    return 1 if verdict == "FAIL" or any(r["status"] == "FAIL" for r in rows) else (2 if verdict == "BLOCKED" or any(r["status"] == "BLOCKED" for r in rows) else 0)


if __name__ == "__main__":
    raise SystemExit(main())
