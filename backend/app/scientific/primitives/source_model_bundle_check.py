"""Shared offline source-model bundle structure, size, geometry, and hash validator."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping

from .source_geometry import DISPLAY_VERTEX_MAPPING_ID, validate_source_model_geometry
from .source_model_approval import (
    APPROVED_ASSET_SHA256,
    APPROVED_DISPLAY_SURFACE_SHA256,
    APPROVED_MNE_VERSION,
    APPROVED_SOURCE_ALGORITHM_VERSION,
    APPROVED_SOURCE_MODEL_ID,
    APPROVED_SOURCE_MODEL_LICENSE_REVIEWED,
    APPROVED_SOURCE_MODEL_VERSION,
    APPROVED_VALIDATION_REPORT_SHA256,
)

REQUIRED_SOURCE_BUNDLE_FILES: tuple[str, ...] = (
    "fsaverage-bem-sol.fif",
    "fsaverage-src.fif",
    "fsaverage-trans.fif",
    "LICENSE_NOTICE.txt",
    "validation_report.json",
    "manifest.json",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def verify_bundle_structure_and_assets(
    bundle_dir: Path,
    *,
    require_release_approval: bool = True,
    verify_geometry: bool = True,
    content_hashes: Mapping[str, str] | None = None,
) -> tuple[list[str], dict[str, object] | None]:
    """Validate file inventory, manifest identity, sizes, geometry fields, and hashes."""
    base = bundle_dir.resolve()
    errors = [f"missing required file: {name}" for name in REQUIRED_SOURCE_BUNDLE_FILES if not (base / name).is_file()]
    if errors:
        return errors, None

    try:
        manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            return ["manifest.json must be a JSON object"], None
    except (OSError, json.JSONDecodeError) as exc:
        return [f"manifest.json is invalid: {exc}"], None

    digests = manifest.get("sha256")
    sizes = manifest.get("sizes_bytes")
    if not isinstance(digests, dict):
        errors.append("manifest.sha256 must be an object")
    if not isinstance(sizes, dict):
        errors.append("manifest.sizes_bytes must be an object")

    expected_identity = {
        "model_id": APPROVED_SOURCE_MODEL_ID,
        "model_version": APPROVED_SOURCE_MODEL_VERSION,
        "algorithm_version": APPROVED_SOURCE_ALGORITHM_VERSION,
        "mne_version": APPROVED_MNE_VERSION,
    }
    errors.extend(
        f"manifest {key} mismatch: expected {expected!r}, got {manifest.get(key)!r}"
        for key, expected in expected_identity.items()
        if manifest.get(key) != expected
    )

    if isinstance(digests, dict):
        for name, approved_digest in APPROVED_ASSET_SHA256.items():
            asset_path = base / name
            expected = str(digests.get(name, "")).strip().lower()
            actual = (content_hashes or {}).get(str(asset_path)) or sha256_file(asset_path)
            if expected != approved_digest or actual != approved_digest:
                errors.append(f"asset is not the release-pinned byte sequence: {name}")

    if isinstance(sizes, dict):
        for name in (*APPROVED_ASSET_SHA256.keys(), "validation_report.json"):
            actual_size = (base / name).stat().st_size
            recorded_size = sizes.get(name)
            if not isinstance(recorded_size, int) or recorded_size != actual_size:
                errors.append(f"manifest sizes_bytes mismatch for {name}: recorded={recorded_size!r}, actual={actual_size}")

    geom = manifest.get("geometry")
    if not isinstance(geom, dict):
        errors.append("manifest.geometry must be an object")
    else:
        if geom.get("geometry_verified") is not True:
            errors.append("manifest.geometry.geometry_verified must be true")
        if geom.get("vertex_mapping_id") != DISPLAY_VERTEX_MAPPING_ID:
            errors.append(
                f"manifest.geometry.vertex_mapping_id mismatch: {geom.get('vertex_mapping_id')!r} != {DISPLAY_VERTEX_MAPPING_ID!r}"
            )
        if str(geom.get("display_surface_sha256", "")).strip().lower() != APPROVED_DISPLAY_SURFACE_SHA256:
            errors.append("manifest.geometry.display_surface_sha256 missing or mismatched")
        if verify_geometry:
            try:
                recomputed = validate_source_model_geometry(base)
                if recomputed.get("display_surface_sha256") != APPROVED_DISPLAY_SURFACE_SHA256:
                    errors.append("recomputed display_surface_sha256 does not match approved digest")
            except Exception as exc:
                errors.append(f"geometry validation failed: {exc}")

    validation = manifest.get("scientific_validation")
    if not isinstance(validation, dict) or validation.get("report_file") != "validation_report.json":
        errors.append("manifest scientific_validation must name validation_report.json")
    else:
        report_path = base / "validation_report.json"
        expected_report_sha = str(validation.get("report_sha256", "")).strip().lower()
        actual_report_sha = (content_hashes or {}).get(str(report_path)) or sha256_file(report_path)
        if not expected_report_sha or actual_report_sha != expected_report_sha:
            errors.append("validation_report.json does not match its manifest SHA-256")
        if require_release_approval:
            if validation.get("passed") is not True:
                errors.append("scientific validation report is marked incomplete in the manifest")
            if not APPROVED_SOURCE_MODEL_LICENSE_REVIEWED:
                errors.append("third-party source-model redistribution rights have not been approved")
            if manifest.get("license_verified") is not True:
                errors.append("manifest does not record approved source-model redistribution rights")
            if not APPROVED_VALIDATION_REPORT_SHA256:
                errors.append("scientific validation report has not been independently approved")
            elif actual_report_sha != APPROVED_VALIDATION_REPORT_SHA256:
                errors.append("validation report is not the independently approved report")

    return errors, manifest
