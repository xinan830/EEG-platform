"""Exercise offline asset staging without loading large scientific fixtures."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest


def test_validation_candidate_does_not_publish_until_pinned_and_updates_manifest_version(tmp_path, monkeypatch):
    from scripts import source_localization_validation_report as writer

    asset_dir = tmp_path / "active"
    asset_dir.mkdir()
    manifest_path = asset_dir / "manifest.json"
    report_path = asset_dir / "validation_report.json"
    open_spec_path = tmp_path / "validation-report.md"
    old_report = b"old approved report"
    report_path.write_bytes(old_report)
    manifest = {
        "model_id": writer.APPROVED_SOURCE_MODEL_ID,
        "model_version": writer.APPROVED_SOURCE_MODEL_VERSION,
        "mne_version": writer.APPROVED_MNE_VERSION,
        "algorithm_version": "old-version",
        "sizes_bytes": {report_path.name: len(old_report)},
        "sha256": {},
    }
    old_manifest = json.dumps(manifest).encode()
    manifest_path.write_bytes(old_manifest)
    candidate = {
        "model_id": manifest["model_id"],
        "mne_version": manifest["mne_version"],
        "algorithm_version": writer.SOURCE_LOCALIZATION_ALGORITHM_VERSION,
        "overall_passed": True,
    }
    monkeypatch.setattr(writer, "_render_markdown", lambda _report: "test validation evidence")
    monkeypatch.setattr(writer, "APPROVED_ASSET_SHA256", {})
    candidate_path = writer.write_validation_reports(candidate, tmp_path / "candidate")
    assert report_path.read_bytes() == old_report
    assert manifest_path.read_bytes() == old_manifest

    monkeypatch.setattr(writer, "APPROVED_VALIDATION_REPORT_SHA256", "0" * 64)
    with pytest.raises(ValueError, match="reviewed SHA-256"):
        writer.activate_validation_report(candidate_path, asset_dir, open_spec_path)
    assert report_path.read_bytes() == old_report
    assert manifest_path.read_bytes() == old_manifest

    digest = hashlib.sha256(candidate_path.read_bytes()).hexdigest()
    monkeypatch.setattr(writer, "APPROVED_VALIDATION_REPORT_SHA256", digest)
    monkeypatch.setattr(writer, "inspect_offline_source_model_assets", lambda _path: {
        "available": False, "code": "REJECTED", "message": "test rejection",
    })
    with pytest.raises(RuntimeError, match="test rejection"):
        writer.activate_validation_report(candidate_path, asset_dir, open_spec_path)
    assert report_path.read_bytes() == old_report
    assert manifest_path.read_bytes() == old_manifest
    assert not open_spec_path.exists()

    monkeypatch.setattr(writer, "inspect_offline_source_model_assets", lambda _path: {"available": True})
    writer.activate_validation_report(candidate_path, asset_dir, open_spec_path)
    current_manifest = json.loads(manifest_path.read_bytes())
    assert report_path.read_bytes() == candidate_path.read_bytes()
    assert current_manifest["algorithm_version"] == candidate["algorithm_version"]
    assert current_manifest["scientific_validation"]["report_sha256"] == digest
    assert current_manifest["sizes_bytes"][report_path.name] == len(report_path.read_bytes())
    assert open_spec_path.read_text() == "test validation evidence"


def test_asset_builder_records_destination_names_and_pending_validation(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "scripts/build_source_model_assets.py"
    module_spec = importlib.util.spec_from_file_location("source_asset_builder_test", script)
    assert module_spec is not None and module_spec.loader is not None
    builder = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(builder)
    source_dir = tmp_path / "upstream"
    source_dir.mkdir()
    output_dir = tmp_path / "bundle"
    for source_name, _ in builder.SOURCE_FILE_MAP:
        (source_dir / source_name).write_bytes(f"fixture:{source_name}".encode())
    monkeypatch.setattr(
        builder, "validate_source_model_geometry", lambda _path: {"geometry_verified": True}
    )

    manifest = builder.build_offline_source_bundle(source_dir, output_dir)
    report_path = output_dir / "validation_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    expected_hashes = {
        destination: hashlib.sha256((source_dir / source).read_bytes()).hexdigest()
        for source, destination in builder.SOURCE_FILE_MAP
    }
    assert report["asset_sha256"] == expected_hashes
    assert all(manifest["sha256"][name] == digest for name, digest in expected_hashes.items())
    assert manifest["scientific_validation"]["report_sha256"] == hashlib.sha256(
        report_path.read_bytes()
    ).hexdigest()
    assert report["overall_passed"] is False
    assert report["validation_complete"] is False
    assert manifest["scientific_validation"]["passed"] is False
    assert json.loads((output_dir / "manifest.json").read_text(encoding="utf-8")) == manifest


def test_bundle_validator_catches_missing_geometry_fields_and_stale_sizes(tmp_path: Path, monkeypatch):
    from app.scientific.primitives import DISPLAY_VERTEX_MAPPING_ID
    from app.scientific.primitives.source_model_approval import APPROVED_DISPLAY_SURFACE_SHA256
    import app.scientific.primitives.source_model_bundle_check as bundle_chk

    staged = Path(__file__).resolve().parents[1] / "app" / "assets" / "source_model"
    if not (staged / "manifest.json").is_file():
        return
    # Copy only small metadata files to tmp_path and mock sha256 for large binaries
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    orig_manifest = json.loads((staged / "manifest.json").read_text(encoding="utf-8"))
    for name in ("manifest.json", "validation_report.json", "LICENSE_NOTICE.txt"):
        (bundle_dir / name).write_bytes((staged / name).read_bytes())
    for name in ("fsaverage-bem-sol.fif", "fsaverage-src.fif", "fsaverage-trans.fif"):
        (bundle_dir / name).write_bytes(b"placeholder")

    monkeypatch.setattr(bundle_chk, "validate_source_model_geometry", lambda _p: {
        "geometry_verified": True,
        "vertex_mapping_id": DISPLAY_VERTEX_MAPPING_ID,
        "display_surface_sha256": APPROVED_DISPLAY_SURFACE_SHA256,
    })

    # Stale sizes_bytes for validation_report.json must fail even in integrity-only mode
    stale_manifest = dict(orig_manifest)
    stale_sizes = dict(orig_manifest.get("sizes_bytes", {}))
    stale_sizes["validation_report.json"] = 123
    stale_manifest["sizes_bytes"] = stale_sizes
    (bundle_dir / "manifest.json").write_text(json.dumps(stale_manifest), encoding="utf-8")
    errs, _ = bundle_chk.verify_bundle_structure_and_assets(bundle_dir, require_release_approval=False)
    assert any("sizes_bytes mismatch for validation_report.json" in e for e in errs)

    # Missing display_surface_sha256 in manifest.geometry must fail
    bad_geom_manifest = dict(orig_manifest)
    bad_geom = dict(orig_manifest.get("geometry", {}))
    bad_geom.pop("display_surface_sha256", None)
    bad_geom_manifest["geometry"] = bad_geom
    (bundle_dir / "manifest.json").write_text(json.dumps(bad_geom_manifest), encoding="utf-8")
    errs2, _ = bundle_chk.verify_bundle_structure_and_assets(bundle_dir, require_release_approval=False)
    assert any("display_surface_sha256" in e for e in errs2)


def test_assess_validation_completeness_rejects_omitted_orientations_seeds_or_deep_dipoles():
    import scripts.run_source_localization_validation as val_mod

    seeds = [1, 2, 3]
    dipoles = [{"vertex": i, "superficial": i < 20} for i in range(30)]
    full_trial = {"n_trials": 90, "dle_median_mm": 1.0, "dle_p90_mm": 5.0, "sd_median_mm": 20.0, "hemisphere_accuracy": 1.0, "failure_rate": 0.0}
    full_trial["failures"] = 0
    full_trial["trials"] = [{"seed": seed, "vertex": i, "dle_mm": 1.0, "sd_mm": 20.0}
                            for seed in seeds for i in range(30)]
    conds = {
        "nominal_all_snr5": full_trial,
        "nominal_all_snr10": full_trial,
        "low_snr3": full_trial,
        "jitter_5mm_snr5": full_trial,
        "independent_four_layer_sphere_sigma0042_snr5": full_trial,
        "combined_sphere_jitter_low_snr3": full_trial,
    }
    ori = {"normal": full_trial, "oblique_45": full_trial, "tangential": full_trial}
    bem = {"bem_sigma_0.0042": full_trial, "bem_sigma_0.0100": full_trial}
    sphere = {"sphere_sigma_0.0042": full_trial, "sphere_sigma_0.0060": full_trial, "sphere_sigma_0.0100": full_trial}
    checks = {k: True for k in val_mod.APPROVED_REQUIRED_VALIDATION_CHECKS}

    ok, gaps = val_mod.assess_validation_completeness(
        seeds=seeds, dipoles=dipoles, conditions=conds, orientation_sweep=ori,
        bem_conductivity_sweep=bem, sphere_conductivity_sweep=sphere, checks=checks,
    )
    assert ok is True and gaps == []

    # Drop one orientation -> incomplete
    ok_ori, gaps_ori = val_mod.assess_validation_completeness(
        seeds=seeds, dipoles=dipoles, conditions=conds,
        orientation_sweep={"normal": full_trial, "oblique_45": full_trial},
        bem_conductivity_sweep=bem, sphere_conductivity_sweep=sphere, checks=checks,
    )
    assert ok_ori is False and any("tangential" in g for g in gaps_ori)

    # Drop deep dipoles -> incomplete
    ok_deep, gaps_deep = val_mod.assess_validation_completeness(
        seeds=seeds, dipoles=[{"vertex": i, "superficial": True} for i in range(30)], conditions=conds,
        orientation_sweep=ori, bem_conductivity_sweep=bem, sphere_conductivity_sweep=sphere, checks=checks,
    )
    assert ok_deep is False and any("deep" in g for g in gaps_deep)


    incomplete = {key: value for key, value in conds.items() if not key.startswith("combined_")}
    failed = {**ori, "tangential": {**full_trial, "failures": 90, "dle_median_mm": float("nan")}}
    ok, gaps = val_mod.assess_validation_completeness(
        seeds=seeds, dipoles=dipoles, conditions=incomplete, orientation_sweep=failed,
        bem_conductivity_sweep=bem, sphere_conductivity_sweep=sphere, checks=checks,
    )
    assert not ok
    assert any("combined_sphere" in gap for gap in gaps)
    assert any("tangential" in gap for gap in gaps)
