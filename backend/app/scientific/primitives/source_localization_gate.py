"""Offline asset integrity inspection; never authorizes an unvalidated source solver."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping

SOURCE_LOCALIZATION_GATE_VERSION = "template-source-gate-v2"
TEMPLATE_BOUNDARY_NOTICE = "标准模板估计，非个体 MRI 定位；未通过离线资产与仿真门禁前不可用于真实录音。"
REQUIRED_FORWARD_ASSETS: tuple[str, ...] = (
    "fsaverage-bem-sol.fif",
    "fsaverage-src.fif",
    "fsaverage-trans.fif",
    "manifest.json",
)


def inspect_offline_source_model_assets(asset_dir: Path | str | None = None) -> dict[str, object]:
    """Verify bundled offline forward-model assets without ever triggering network downloads."""
    base = Path(asset_dir) if asset_dir is not None else (
        Path(__file__).resolve().parents[2] / "assets" / "source_model"
    )
    missing = [name for name in REQUIRED_FORWARD_ASSETS if not (base / name).is_file()]
    if missing:
        return {
            "gate_version": SOURCE_LOCALIZATION_GATE_VERSION,
            "available": False,
            "assets_verified": False,
            "code": "SOURCE_MODEL_ASSETS_UNAVAILABLE",
            "message": "标准模板源定位离线资产未随应用打包，已按阶段 3 硬门槛禁止执行。",
            "boundary_notice": TEMPLATE_BOUNDARY_NOTICE,
            "asset_dir": str(base),
            "missing_assets": missing,
            "network_fetch_allowed": False,
        }

    try:
        manifest: Mapping[str, object] = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
        digests = manifest.get("sha256")
        if not isinstance(digests, Mapping):
            raise ValueError("missing sha256 map")
        for name in REQUIRED_FORWARD_ASSETS[:-1]:
            expected = str(digests.get(name, "")).strip().lower()
            actual = hashlib.sha256((base / name).read_bytes()).hexdigest().lower()
            if not expected or actual != expected:
                return {
                    "gate_version": SOURCE_LOCALIZATION_GATE_VERSION,
                    "available": False,
                    "assets_verified": False,
                    "code": "SOURCE_MODEL_ASSET_HASH_MISMATCH",
                    "message": f"离线源定位资产校验失败：{name}",
                    "boundary_notice": TEMPLATE_BOUNDARY_NOTICE,
                    "asset_dir": str(base),
                    "missing_assets": [name],
                    "network_fetch_allowed": False,
                }
    except Exception:
        return {
            "gate_version": SOURCE_LOCALIZATION_GATE_VERSION,
            "available": False,
            "assets_verified": False,
            "code": "SOURCE_MODEL_MANIFEST_INVALID",
            "message": "离线源定位资产清单无效或损坏。",
            "boundary_notice": TEMPLATE_BOUNDARY_NOTICE,
            "asset_dir": str(base),
            "missing_assets": ["manifest.json"],
            "network_fetch_allowed": False,
        }

    return {
        "gate_version": SOURCE_LOCALIZATION_GATE_VERSION,
        "available": False,
        "assets_verified": True,
        "code": "SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED",
        "message": "资产哈希通过；许可、几何、求解器与模拟源定位误差尚未通过科研验收，禁止执行。",
        "boundary_notice": TEMPLATE_BOUNDARY_NOTICE,
        "asset_dir": str(base),
        "missing_assets": [],
        "network_fetch_allowed": False,
    }
