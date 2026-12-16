"""Fail-closed tests for the standard-template source-localization gate."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import app.scientific.primitives.source_localization_gate as gate
from app.scientific.primitives.source_geometry import (
    DISPLAY_FSAVERAGE_MODEL_ID,
    DISPLAY_VERTEX_MAPPING_ID,
    EXPECTED_HEMI_VERTICES,
    EXPECTED_TOTAL_VERTICES,
    validate_display_surface_compatibility,
)
from app.scientific.primitives.source_model_approval import (
    APPROVED_REQUIRED_VALIDATION_CHECKS,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _approved_fixture(tmp_path: Path, monkeypatch) -> None:
    """Build synthetic bytes with test-pinned approval; production pins remain unchanged."""
    asset_names = ("fsaverage-bem-sol.fif", "fsaverage-src.fif", "fsaverage-trans.fif", "LICENSE_NOTICE.txt")
    digests: dict[str, str] = {}
    for name in asset_names:
        path = tmp_path / name
        path.write_bytes(("test-only:" + name).encode("utf-8"))
        digests[name] = _sha256(path)

    prim_dir = Path(__file__).resolve().parents[1] / "app" / "scientific" / "primitives"
    report = {
        "validation_profile": gate.APPROVED_VALIDATION_PROFILE,
        "algorithm_version": gate.APPROVED_SOURCE_ALGORITHM_VERSION,
        "model_id": gate.APPROVED_SOURCE_MODEL_ID,
        "mne_version": gate.APPROVED_MNE_VERSION,
        "validation_complete": True,
        "approval_eligible": True,
        "numeric_checks_passed": True,
        "overall_passed": True,
        "coverage_gaps": [],
        "source_revision": "test-revision",
        "validation_code_dirty": False,
        "validation_code_sha256": {
            "backend/app/scientific/primitives/source_forward_inverse.py": _sha256(prim_dir / "source_forward_inverse.py"),
            "backend/app/scientific/primitives/source_geometry.py": _sha256(prim_dir / "source_geometry.py"),
        },
        "runtime_versions": {"python": "3.12.0", "numpy": "2.5.5", "mne": "1.13.2"},
        "required_checks": list(APPROVED_REQUIRED_VALIDATION_CHECKS),
        "checks": {name: True for name in APPROVED_REQUIRED_VALIDATION_CHECKS},
        "seeds": [11, 23, 37],
        "seed_count": 3,
        "case_count": 30,
        "asset_sha256": {key: value for key, value in digests.items() if key.endswith(".fif")},
    }
    report_path = tmp_path / "validation_report.json"
    report_path.write_text(json.dumps(report, separators=(",", ":")), encoding="utf-8")
    report_sha = _sha256(report_path)
    monkeypatch.setattr(gate, "APPROVED_ASSET_SHA256", digests)
    monkeypatch.setattr(gate, "APPROVED_SOURCE_MODEL_LICENSE_REVIEWED", True)
    monkeypatch.setattr(gate, "APPROVED_DISPLAY_SURFACE_SHA256", "display-test-sha")
    monkeypatch.setattr(gate, "APPROVED_VALIDATION_REPORT_SHA256", report_sha)
    monkeypatch.setattr(
        gate,
        "validate_source_model_geometry",
        lambda _base: {
            "display_surface_sha256": "display-test-sha",
            "vertex_mapping_id": DISPLAY_VERTEX_MAPPING_ID,
        },
    )

    manifest = {
        "model_id": gate.APPROVED_SOURCE_MODEL_ID,
        "model_version": gate.APPROVED_SOURCE_MODEL_VERSION,
        "algorithm_version": gate.APPROVED_SOURCE_ALGORITHM_VERSION,
        "mne_version": gate.APPROVED_MNE_VERSION,
        "license_verified": True,
        "geometry": {
            "geometry_verified": True,
            "vertex_mapping_id": DISPLAY_VERTEX_MAPPING_ID,
            "display_surface_sha256": "display-test-sha",
        },
        "sha256": digests,
        "sizes_bytes": {
            **{name: (tmp_path / name).stat().st_size for name in digests},
            "validation_report.json": report_path.stat().st_size,
        },
        "scientific_validation": {
            "passed": True,
            "report_file": "validation_report.json",
            "report_sha256": report_sha,
        },
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_source_localization_gate_blocks_when_offline_assets_missing(tmp_path: Path):
    status = gate.inspect_offline_source_model_assets(tmp_path / "missing_bundle")
    assert status["available"] is False
    assert status["code"] == "SOURCE_MODEL_ASSETS_UNAVAILABLE"
    assert status["network_fetch_allowed"] is False
    assert "fsaverage-bem-sol.fif" in status["missing_assets"]
    assert status["assets_verified"] is False


def test_manifest_claims_and_arbitrary_bytes_cannot_authorize_solver(tmp_path: Path):
    for name in gate.REQUIRED_FORWARD_ASSETS:
        (tmp_path / name).write_bytes(b"manifest claims pass; this is not an approved model")
    manifest = {
        "model_id": gate.APPROVED_SOURCE_MODEL_ID,
        "model_version": gate.APPROVED_SOURCE_MODEL_VERSION,
        "algorithm_version": gate.APPROVED_SOURCE_ALGORITHM_VERSION,
        "mne_version": gate.APPROVED_MNE_VERSION,
        "license_verified": True,
        "sha256": {name: _sha256(tmp_path / name) for name in gate.APPROVED_ASSET_SHA256},
        "scientific_validation": {"passed": True, "report_file": "validation_report.json"},
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    status = gate.inspect_offline_source_model_assets(tmp_path)
    assert status["available"] is False
    assert status["code"] == "SOURCE_MODEL_ASSET_HASH_MISMATCH"


def test_only_exact_reviewed_report_can_authorize_and_mutation_invalidates_cache(tmp_path: Path, monkeypatch):
    _approved_fixture(tmp_path, monkeypatch)
    ready = gate.inspect_offline_source_model_assets(tmp_path)
    assert ready["available"] is True
    assert ready["assets_verified"] is True
    assert ready["license_verified"] is True
    assert ready["geometry_verified"] is True
    assert ready["scientific_validation_passed"] is True

    asset = tmp_path / "fsaverage-src.fif"
    original_mtime_ns = asset.stat().st_mtime_ns
    original = asset.read_bytes()
    asset.write_bytes(original[:-1] + bytes((original[-1] ^ 1,)))
    os.utime(asset, ns=(original_mtime_ns, original_mtime_ns))
    blocked = gate.inspect_offline_source_model_assets(tmp_path)
    assert blocked["available"] is False
    assert blocked["code"] == "SOURCE_MODEL_ASSET_HASH_MISMATCH"


def test_local_research_requires_scientific_approval_and_frozen_runtime_requires_redistribution_approval(
    tmp_path: Path, monkeypatch,
):
    _approved_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(gate, "APPROVED_SOURCE_MODEL_LICENSE_REVIEWED", False)
    local = gate.inspect_offline_source_model_assets(tmp_path)
    assert local["available"] is True
    assert local["license_verified"] is False

    with monkeypatch.context() as frozen_runtime:
        frozen_runtime.setattr(gate.sys, "frozen", True, raising=False)
        gate.invalidate_source_model_gate_cache()
        packaged = gate.inspect_offline_source_model_assets(tmp_path)
    assert packaged["assets_verified"] is True
    assert packaged["license_verified"] is False
    assert packaged["available"] is False
    assert packaged["code"] == "SOURCE_MODEL_LICENSE_REVIEW_REQUIRED"

    gate.invalidate_source_model_gate_cache()
    monkeypatch.setattr(gate, "APPROVED_VALIDATION_REPORT_SHA256", "0" * 64)
    status = gate.inspect_offline_source_model_assets(tmp_path)
    assert status["assets_verified"] is True
    assert status["license_verified"] is False
    assert status["available"] is False
    assert status["code"] == "SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED"


def test_runtime_and_manifest_versions_must_match_reviewed_version(tmp_path: Path, monkeypatch):
    from app.scientific.primitives import source_forward_inverse

    _approved_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(source_forward_inverse, "SOURCE_LOCALIZATION_ALGORITHM_VERSION", "source-test-new-version")
    status = gate.inspect_offline_source_model_assets(tmp_path)
    assert status["available"] is False
    assert status["assets_verified"] is True
    assert status["code"] == "SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED"
    assert "source-test-new-version" in status["message"]


def test_incomplete_validation_report_cannot_authorize_even_with_matching_pin(tmp_path: Path, monkeypatch):
    _approved_fixture(tmp_path, monkeypatch)
    report_path = tmp_path / "validation_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["validation_complete"] = False
    report["approval_eligible"] = False
    report["numeric_checks_passed"] = False
    report["overall_passed"] = False
    report["coverage_gaps"] = ["multi-seed matrix incomplete"]
    report_path.write_text(json.dumps(report, separators=(",", ":")), encoding="utf-8")
    digest = _sha256(report_path)
    monkeypatch.setattr(gate, "APPROVED_VALIDATION_REPORT_SHA256", digest)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["scientific_validation"]["report_sha256"] = digest
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    status = gate.inspect_offline_source_model_assets(tmp_path)
    assert status["available"] is False
    assert status["scientific_validation_passed"] is False


def test_report_path_cannot_be_redirected(tmp_path: Path, monkeypatch):
    _approved_fixture(tmp_path, monkeypatch)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["scientific_validation"]["report_file"] = "../outside.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    status = gate.inspect_offline_source_model_assets(tmp_path)
    assert status["available"] is False
    assert status["scientific_validation_passed"] is False


def test_display_surface_requires_source_vertex_mapping_identity():
    ok, _ = validate_display_surface_compatibility(
        DISPLAY_FSAVERAGE_MODEL_ID, EXPECTED_TOTAL_VERTICES, EXPECTED_HEMI_VERTICES,
        EXPECTED_HEMI_VERTICES, "gnm_native", DISPLAY_VERTEX_MAPPING_ID,
    )
    assert ok is True
    no_mapping, reason = validate_display_surface_compatibility(
        DISPLAY_FSAVERAGE_MODEL_ID, EXPECTED_TOTAL_VERTICES, EXPECTED_HEMI_VERTICES,
        EXPECTED_HEMI_VERTICES, "gnm_native",
    )
    assert no_mapping is False and "映射" in reason

    allen_ok, allen_reason = validate_display_surface_compatibility(
        "allen-vh-m-cortex-v1", EXPECTED_TOTAL_VERTICES, EXPECTED_HEMI_VERTICES,
        EXPECTED_HEMI_VERTICES, "gnm_native", DISPLAY_VERTEX_MAPPING_ID,
    )
    assert allen_ok is False and "Allen" in allen_reason


def test_fast_cached_gate_status_avoids_stale_metadata_without_breaking_strict_check(tmp_path: Path, monkeypatch):
    gate.invalidate_source_model_gate_cache()
    _approved_fixture(tmp_path, monkeypatch)

    calls = 0
    original_inspect = gate._inspect_offline_source_model_assets

    def _counting_inspect(asset_dir=None, content_hashes=None):
        nonlocal calls
        calls += 1
        return original_inspect(asset_dir, content_hashes)

    monkeypatch.setattr(gate, "_inspect_offline_source_model_assets", _counting_inspect)
    first = gate.get_cached_source_model_gate_status(tmp_path)
    second = gate.get_cached_source_model_gate_status(tmp_path)
    assert first["available"] is True and second["available"] is True
    assert calls == 1  # second call hits fast stat+metadata cache without re-hashing

    # Strict inspect_offline_source_model_assets still detects same-size/same-mtime bit flips.
    asset = tmp_path / "fsaverage-src.fif"
    original_mtime_ns = asset.stat().st_mtime_ns
    original = asset.read_bytes()
    asset.write_bytes(original[:-1] + bytes((original[-1] ^ 1,)))
    os.utime(asset, ns=(original_mtime_ns, original_mtime_ns))
    strict_after = gate.inspect_offline_source_model_assets(tmp_path)
    assert strict_after["available"] is False
    assert strict_after["code"] == "SOURCE_MODEL_ASSET_HASH_MISMATCH"
