"""Offline scientific validation for fsaverage template EEG source localization."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
from typing import Any

import mne
from mne._fiff.proj import make_projector
import numpy as np

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
for _p in (str(BACKEND_ROOT), str(SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.scientific.primitives.source_forward_inverse import (
    DEFAULT_DEPTH,
    DEFAULT_LOOSE,
    DEFAULT_SNR,
    SOURCE_LOCALIZATION_ALGORITHM_VERSION,
    SOURCE_LOCALIZATION_METHOD,
    SOURCE_MODEL_ID,
    build_average_reference_projector,
    _build_template_forward_operator_unchecked,
    _solve_template_sloreta_unchecked,
)
from app.scientific.primitives.source_geometry import STANDARD_19_EEG_CHANNELS
from app.scientific.primitives.source_model_approval import (
    APPROVED_MIN_VALIDATION_CASES,
    APPROVED_MIN_VALIDATION_SEEDS,
    APPROVED_REQUIRED_VALIDATION_CHECKS,
    APPROVED_VALIDATION_PROFILE,
)
from source_localization_validation_report import activate_validation_report, write_validation_reports
from source_localization_validation_sim import (
    build_bem_skull_conductivity_gain,
    build_jittered_gain,
    build_sphere_forward,
    evaluate_condition,
    select_distributed_dipoles,
    simulate_sensor_eeg,
)

ASSET_DIR = BACKEND_ROOT / "app" / "assets" / "source_model"
OPENSPEC_REPORT_PATH = (
    BACKEND_ROOT.parent / "openspec" / "changes" / "build-template-eeg-source-localization" / "validation-report.md"
)
CANDIDATE_DIR = BACKEND_ROOT / ".tmp" / "source-localization-validation"
SEEDS = [20261215, 20261216, 20261217]


def _check_invariants(bundle: dict[str, object]) -> dict[str, object]:
    """Verify data/leadfield projection consistency, permutation invariance, and REF/AVG equivalence."""
    gain_surf = np.asarray(bundle["gain_surf"], dtype=np.float64)
    info_proj = bundle["info_proj"]
    n_ch = gain_surf.shape[0]
    proj = build_average_reference_projector(n_ch)
    mne_proj_mat, _, _ = make_projector(info_proj["projs"], list(STANDARD_19_EEG_CHANNELS))
    leadfield_proj_err = float(np.max(np.abs((mne_proj_mat @ gain_surf) - (proj @ gain_surf))))
    proj_errs, ref_avg_errs, perm_errs = [], [], []

    for seed in SEEDS:
        rng = np.random.default_rng(seed)
        data_phys, _ = simulate_sensor_eeg(gain_surf, 500, 10.0, rng, sfreq_hz=250.0, n_times=125)
        data_ref = data_phys - data_phys[:, [9]]
        data_avg = data_phys - np.mean(data_phys, axis=1, keepdims=True)
        proj_errs.append(float(np.max(np.abs((proj @ data_ref.T) - (proj @ data_avg.T)))))

        res_ref = _solve_template_sloreta_unchecked(data_ref, 250.0, STANDARD_19_EEG_CHANNELS, fwd_bundle=bundle)
        res_avg = _solve_template_sloreta_unchecked(data_avg, 250.0, STANDARD_19_EEG_CHANNELS, fwd_bundle=bundle)
        ref_avg_errs.append(float(np.max(np.abs(res_ref.scores - res_avg.scores))))

        perm = rng.permutation(n_ch)
        perm_channels = [STANDARD_19_EEG_CHANNELS[i] for i in perm]
        perm_bundle = _build_template_forward_operator_unchecked(perm_channels, asset_dir=ASSET_DIR)
        res_perm = _solve_template_sloreta_unchecked(data_ref[:, perm], 250.0, perm_channels, fwd_bundle=perm_bundle)
        perm_errs.append(float(np.max(np.abs(res_ref.scores - res_perm.scores))))

    return {
        "projection_consistency_err": max(max(proj_errs), leadfield_proj_err),
        "leadfield_projection_err": leadfield_proj_err,
        "ref_avg_equivalence_err": max(ref_avg_errs),
        "permutation_invariance_err": max(perm_errs),
    }


def assess_validation_completeness(
    *,
    seeds: list[int],
    dipoles: list[dict[str, object]],
    conditions: dict[str, dict[str, Any]],
    orientation_sweep: dict[str, dict[str, Any]],
    bem_conductivity_sweep: dict[str, dict[str, Any]],
    sphere_conductivity_sweep: dict[str, dict[str, Any]],
    checks: dict[str, bool],
) -> tuple[bool, list[str]]:
    """Programmatically derive validation completeness & coverage gaps (never hardcoded)."""
    gaps: list[str] = []
    unique_seeds = {int(s) for s in seeds}
    if len(unique_seeds) < APPROVED_MIN_VALIDATION_SEEDS:
        gaps.append(f"seed_count={len(unique_seeds)} < required {APPROVED_MIN_VALIDATION_SEEDS}")
    if len(dipoles) < APPROVED_MIN_VALIDATION_CASES:
        gaps.append(f"case_count={len(dipoles)} < required {APPROVED_MIN_VALIDATION_CASES}")

    n_sup = sum(1 for d in dipoles if d.get("superficial"))
    n_deep = sum(1 for d in dipoles if not d.get("superficial"))
    if n_sup == 0 or n_deep == 0:
        gaps.append(f"missing superficial ({n_sup}) or deep ({n_deep}) dipole coverage")

    vertices = {int(d["vertex"]) for d in dipoles}
    if len(vertices) != len(dipoles) or len(unique_seeds) != len(seeds):
        gaps.append("duplicate source positions or seeds")

    expected = {(seed, vertex) for seed in unique_seeds for vertex in vertices}
    metrics = ("dle_median_mm", "dle_p90_mm", "sd_median_mm", "hemisphere_accuracy", "failure_rate")
    groups = (
        (conditions, ("nominal_all_snr5", "nominal_all_snr10", "low_snr3", "jitter_5mm_snr5",
                      "independent_four_layer_sphere_sigma0042_snr5", "combined_sphere_jitter_low_snr3")),
        (orientation_sweep, ("normal", "oblique_45", "tangential")),
        (bem_conductivity_sweep, ("bem_sigma_0.0042", "bem_sigma_0.0100")),
        (sphere_conductivity_sweep, ("sphere_sigma_0.0042", "sphere_sigma_0.0060", "sphere_sigma_0.0100")),
    )
    for group, names in groups:
        for name in names:
            result = group.get(name, {})
            rows = result.get("trials", [])
            if (result.get("n_trials") != len(expected) or len(rows) != len(expected)
                or result.get("failures") != 0 or result.get("failure_rate") != 0
                or not all(math.isfinite(float(result.get(key, math.nan))) for key in metrics)
                or {(row.get("seed"), row.get("vertex")) for row in rows} != expected
                or any(row.get("failed") or not all(
                    math.isfinite(float(row.get(key, math.nan))) for key in ("dle_mm", "sd_mm")
                ) for row in rows)):
                gaps.append(f"incomplete or unsuccessful validation group: {name}")

    missing_checks = [k for k in APPROVED_REQUIRED_VALIDATION_CHECKS if k not in checks]
    if missing_checks:
        gaps.append(f"missing required checks: {missing_checks}")

    return len(gaps) == 0, gaps


def _validation_provenance() -> dict[str, object]:
    """Record exact scientific code inputs and runtime versions (excluding release pins)."""
    code_files = (
        Path(__file__).resolve(),
        Path(__file__).resolve().parent / "source_localization_validation_sim.py",
        Path(__file__).resolve().parent / "source_localization_validation_report.py",
        Path(__file__).resolve().parents[1] / "app/scientific/primitives/source_forward_inverse.py",
        Path(__file__).resolve().parents[1] / "app/scientific/primitives/source_geometry.py",
        Path(__file__).resolve().parents[1] / "app/scientific/primitives/source_model_approval.py",
    )
    hashes = {
        p.relative_to(BACKEND_ROOT.parent).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in code_files
    }
    try:
        revision = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=BACKEND_ROOT.parent, check=True, capture_output=True, text=True
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain", "--", *[p.relative_to(BACKEND_ROOT.parent).as_posix() for p in code_files]],
            cwd=BACKEND_ROOT.parent, check=True, capture_output=True, text=True,
        ).stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        revision, dirty = "unavailable", True
    return {
        "source_revision": revision,
        "validation_code_dirty": dirty,
        "validation_code_sha256": hashes,
        "runtime_versions": {
            "python": platform.python_version(),
            "mne": mne.__version__,
            "numpy": np.__version__,
        },
    }


def run_validation() -> None:
    provenance = _validation_provenance()
    bundle = _build_template_forward_operator_unchecked(STANDARD_19_EEG_CHANNELS, asset_dir=ASSET_DIR)
    gain_surf = np.asarray(bundle["gain_surf"], dtype=np.float64)
    src_rr_head = np.asarray(bundle["src_rr_head"], dtype=np.float64)
    lh_nuse = int(bundle["lh_nuse"])

    src = mne.read_source_spaces(str(ASSET_DIR / "fsaverage-src.fif"), verbose="ERROR")
    bem = mne.read_bem_solution(str(ASSET_DIR / "fsaverage-bem-sol.fif"), verbose="ERROR")
    trans = mne.read_trans(str(ASSET_DIR / "fsaverage-trans.fif"), verbose="ERROR")

    sphere_0042, sphere_vmap, active_mask = build_sphere_forward(src, trans, skull_sigma=0.0042)
    sphere_0060, _, _ = build_sphere_forward(src, trans, skull_sigma=0.0060)
    sphere_0100, _, _ = build_sphere_forward(src, trans, skull_sigma=0.0100)
    sphere_comb, comb_vmap, _ = build_sphere_forward(
        src, trans, skull_sigma=0.0042, jitter_rng=np.random.default_rng(SEEDS[0])
    )
    bem_0042 = build_bem_skull_conductivity_gain(src, bem, trans, skull_sigma=0.0042)
    bem_0100 = build_bem_skull_conductivity_gain(src, bem, trans, skull_sigma=0.0100)
    jitter_gains = [build_jittered_gain(src, bem, trans, np.random.default_rng(s)) for s in SEEDS]

    dipoles = select_distributed_dipoles(src_rr_head, lh_nuse, active_mask)
    superficial_dipoles = [d for d in dipoles if d["superficial"]]
    deep_dipoles = [d for d in dipoles if not d["superficial"]]

    invariants = _check_invariants(bundle)
    method_cmp = {
        f"{m}_loose{l_val}": evaluate_condition(
            dipoles=superficial_dipoles, fwd_gains_by_seed=gain_surf, sim_vertex_map=None,
            bundle=bundle, snr=5.0, loose=l_val, method=m, seeds=SEEDS,
        )
        for m in ("dSPM", "sLORETA")
        for l_val in (0.0, 0.2, 1.0)
    }
    covariance_cmp = {
        mode: evaluate_condition(
            dipoles=superficial_dipoles, fwd_gains_by_seed=gain_surf, sim_vertex_map=None,
            bundle=bundle, snr=5.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD,
            seeds=SEEDS, noise_cov_mode=mode,
        )
        for mode in ("ad_hoc_diagonal", "empirical_shrunk")
    }
    orientation_sweep = {
        ori: evaluate_condition(
            dipoles=dipoles, fwd_gains_by_seed=gain_surf, sim_vertex_map=None,
            bundle=bundle, snr=5.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD,
            seeds=SEEDS, orientation=ori,
        )
        for ori in ("normal", "oblique_45", "tangential")
    }
    bem_conductivity_sweep = {
        f"bem_sigma_{label}": evaluate_condition(
            dipoles=dipoles, fwd_gains_by_seed=bg, sim_vertex_map=None,
            bundle=bundle, snr=5.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
        )
        for label, bg in (("0.0042", bem_0042), ("0.0100", bem_0100))
    }
    conductivity_sweep = {
        f"sphere_sigma_{label}": evaluate_condition(
            dipoles=dipoles, fwd_gains_by_seed=sg, sim_vertex_map=sphere_vmap,
            bundle=bundle, snr=5.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
        )
        for label, sg in (("0.0042", sphere_0042), ("0.0060", sphere_0060), ("0.0100", sphere_0100))
    }

    nom_snr5_all = orientation_sweep["normal"]
    nom_snr5_sup = evaluate_condition(
        dipoles=superficial_dipoles, fwd_gains_by_seed=gain_surf, sim_vertex_map=None,
        bundle=bundle, snr=5.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
    )
    nom_snr5_deep = evaluate_condition(
        dipoles=deep_dipoles, fwd_gains_by_seed=gain_surf, sim_vertex_map=None,
        bundle=bundle, snr=5.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
    )
    nom_snr10 = evaluate_condition(
        dipoles=dipoles, fwd_gains_by_seed=gain_surf, sim_vertex_map=None,
        bundle=bundle, snr=10.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
    )
    low_snr3 = evaluate_condition(
        dipoles=dipoles, fwd_gains_by_seed=gain_surf, sim_vertex_map=None,
        bundle=bundle, snr=3.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
    )
    jitter_5mm = evaluate_condition(
        dipoles=dipoles, fwd_gains_by_seed=jitter_gains, sim_vertex_map=None,
        bundle=bundle, snr=5.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
    )
    sphere_bench = conductivity_sweep["sphere_sigma_0.0042"]
    combined_pert = evaluate_condition(
        dipoles=dipoles, fwd_gains_by_seed=sphere_comb, sim_vertex_map=comb_vmap,
        bundle=bundle, snr=3.0, loose=DEFAULT_LOOSE, method=SOURCE_LOCALIZATION_METHOD, seeds=SEEDS,
    )

    conditions = {
        "nominal_all_snr5": nom_snr5_all,
        "nominal_superficial_snr5": nom_snr5_sup,
        "nominal_deep_snr5": nom_snr5_deep,
        "nominal_all_snr10": nom_snr10,
        "low_snr3": low_snr3,
        "jitter_5mm_snr5": jitter_5mm,
        "independent_four_layer_sphere_sigma0042_snr5": sphere_bench,
        "combined_sphere_jitter_low_snr3": combined_pert,
    }
    bem_max_dle = max(v["dle_median_mm"] for v in bem_conductivity_sweep.values())
    bem_min_hemi = min(v["hemisphere_accuracy"] for v in bem_conductivity_sweep.values())
    checks = {
        "projection_consistency": invariants["projection_consistency_err"] <= 1e-12,
        "permutation_invariance": invariants["permutation_invariance_err"] <= 1e-10,
        "ref_avg_equivalence": invariants["ref_avg_equivalence_err"] <= 1e-10,
        "nominal_snr5_dle_median": nom_snr5_all["dle_median_mm"] <= 25.0,
        "nominal_snr5_dle_p90": nom_snr5_all["dle_p90_mm"] <= 40.0,
        "nominal_snr5_hemi_acc": nom_snr5_all["hemisphere_accuracy"] >= 0.90,
        "nominal_snr5_failures": nom_snr5_all["failure_rate"] == 0.0,
        "jitter_5mm_dle_median": jitter_5mm["dle_median_mm"] <= 30.0,
        "jitter_5mm_hemi_acc": jitter_5mm["hemisphere_accuracy"] >= 0.85,
        "low_snr3_dle_median": low_snr3["dle_median_mm"] <= 35.0,
        "sphere_hemi_acc": sphere_bench["hemisphere_accuracy"] >= 0.85,
        "sphere_dle_median": sphere_bench["dle_median_mm"] <= 35.0,
        "sphere_sd_median": sphere_bench["sd_median_mm"] < 65.0,
        "sphere_failures": sphere_bench["failure_rate"] == 0.0,
        "bem_skull_conductivity_dle_median": bem_max_dle <= 30.0,
        "bem_skull_conductivity_hemi_acc": bem_min_hemi >= 0.85,
    }
    numeric_checks_passed = all(checks.values())
    validation_complete, coverage_gaps = assess_validation_completeness(
        seeds=SEEDS,
        dipoles=dipoles,
        conditions=conditions,
        orientation_sweep=orientation_sweep,
        bem_conductivity_sweep=bem_conductivity_sweep,
        sphere_conductivity_sweep=conductivity_sweep,
        checks=checks,
    )
    approval_eligible = numeric_checks_passed and validation_complete
    overall_passed = approval_eligible

    manifest_path = ASSET_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = {
        "validation_profile": APPROVED_VALIDATION_PROFILE,
        "algorithm_version": SOURCE_LOCALIZATION_ALGORITHM_VERSION,
        "model_id": SOURCE_MODEL_ID,
        "mne_version": mne.__version__,
        **provenance,
        "frozen_params": {
            "method": SOURCE_LOCALIZATION_METHOD,
            "loose": DEFAULT_LOOSE,
            "depth": DEFAULT_DEPTH,
            "snr": DEFAULT_SNR,
        },
        "asset_sha256": {
            k: manifest["sha256"][k] for k in ("fsaverage-bem-sol.fif", "fsaverage-src.fif", "fsaverage-trans.fif")
        },
        "invariants": invariants,
        "seeds": SEEDS,
        "seed_count": len(SEEDS),
        "case_count": len(dipoles),
        "validation_complete": validation_complete,
        "approval_eligible": approval_eligible,
        "required_checks": list(APPROVED_REQUIRED_VALIDATION_CHECKS),
        "numeric_checks_passed": numeric_checks_passed,
        "coverage_gaps": coverage_gaps,
        "method_comparison_snr5": method_cmp,
        "covariance_comparison_snr5": covariance_cmp,
        "orientation_sweep_snr5": orientation_sweep,
        "bem_conductivity_sweep_snr5": bem_conductivity_sweep,
        "conductivity_sweep_snr5": conductivity_sweep,
        "conditions": conditions,
        "checks": checks,
        "overall_passed": overall_passed,
    }
    if _validation_provenance() != provenance:
        raise RuntimeError("Validation code or runtime provenance changed during simulation; rerun validation")
    report_path = write_validation_reports(report, CANDIDATE_DIR)
    print(f"Validation overall_passed={overall_passed} (seeds={len(SEEDS)}, cases={len(dipoles)}); report written to {report_path}")
    if not overall_passed:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--activate-report", type=Path, help="Install a candidate whose digest is already pinned in code.")
    args = parser.parse_args()
    if args.activate_report is None:
        run_validation()
    else:
        activate_validation_report(args.activate_report, ASSET_DIR, OPENSPEC_REPORT_PATH)
