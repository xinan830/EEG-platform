"""Tests for Phase 3 standard-template 3D source localization offline asset gate."""

from __future__ import annotations

from pathlib import Path
import hashlib
import json

from app.scientific.primitives.source_localization_gate import (
    SOURCE_LOCALIZATION_GATE_VERSION,
    TEMPLATE_BOUNDARY_NOTICE,
    inspect_offline_source_model_assets,
)


def test_source_localization_gate_blocks_when_offline_assets_missing(tmp_path: Path):
    status = inspect_offline_source_model_assets(tmp_path / "missing_bundle")
    assert status["gate_version"] == SOURCE_LOCALIZATION_GATE_VERSION
    assert status["available"] is False
    assert status["code"] == "SOURCE_MODEL_ASSETS_UNAVAILABLE"
    assert status["network_fetch_allowed"] is False
    assert status["boundary_notice"] == TEMPLATE_BOUNDARY_NOTICE
    assert "fsaverage-bem-sol.fif" in status["missing_assets"]
    assert "fsaverage-src.fif" in status["missing_assets"]
    assert status["assets_verified"] is False

    default_status = inspect_offline_source_model_assets()
    assert default_status["available"] is False
    assert default_status["code"] == "SOURCE_MODEL_ASSETS_UNAVAILABLE"


def test_matching_hashes_never_authorize_unvalidated_solver(tmp_path):
    names = ("fsaverage-bem-sol.fif", "fsaverage-src.fif", "fsaverage-trans.fif")
    content = b"arbitrary bytes, not a valid scientific head model"
    for name in names:
        (tmp_path / name).write_bytes(content)
    manifest = {"sha256": {name: hashlib.sha256(content).hexdigest() for name in names}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    status = inspect_offline_source_model_assets(tmp_path)
    assert status["assets_verified"] is True
    assert status["available"] is False
    assert status["code"] == "SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED"
    (tmp_path / names[0]).write_bytes(b"changed")
    status = inspect_offline_source_model_assets(tmp_path)
    assert status["assets_verified"] is False and status["available"] is False
    assert status["code"] == "SOURCE_MODEL_ASSET_HASH_MISMATCH"
