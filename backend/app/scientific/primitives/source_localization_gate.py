"""Offline asset integrity and scientific validation gate for template source localization."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import sys
import threading
from typing import Mapping

import mne

from .source_geometry import validate_source_model_geometry
from .source_gate_execution_scope import approved_batch_gate
from .source_model_approval import (
    APPROVED_ASSET_SHA256,
    APPROVED_DISPLAY_SURFACE_SHA256,
    APPROVED_MNE_VERSION,
    APPROVED_MIN_VALIDATION_CASES,
    APPROVED_MIN_VALIDATION_SEEDS,
    APPROVED_REQUIRED_VALIDATION_CHECKS,
    APPROVED_SOURCE_MODEL_LICENSE_REVIEWED,
    APPROVED_SOURCE_ALGORITHM_VERSION,
    APPROVED_SOURCE_MODEL_ID,
    APPROVED_SOURCE_MODEL_VERSION,
    APPROVED_VALIDATION_PROFILE,
    APPROVED_VALIDATION_REPORT_SHA256,
)

SOURCE_LOCALIZATION_GATE_VERSION = "template-source-gate-v5"
TEMPLATE_BOUNDARY_NOTICE = "标准模板估计，非个体 MRI 定位；未通过离线资产与仿真门禁前不可用于真实录音。"
TEMPLATE_VALIDATED_NOTICE = "标准模板估计，非个体 MRI 定位"
REQUIRED_FORWARD_ASSETS: tuple[str, ...] = (
    "fsaverage-bem-sol.fif",
    "fsaverage-src.fif",
    "fsaverage-trans.fif",
    "LICENSE_NOTICE.txt",
    "validation_report.json",
    "manifest.json",
)


def _blocked(code: str, message: str, base: Path, *, assets: bool = False, license_ok: bool = False,
             geom_ok: bool = False, missing: list[str] | None = None,
             model_id: str | None = None, model_version: str | None = None) -> dict[str, object]:
    return _gate_payload(
        available=False, assets_verified=assets, license_verified=license_ok, geometry_verified=geom_ok,
        scientific_validation_passed=False, code=code, message=message,
        boundary_notice=TEMPLATE_BOUNDARY_NOTICE, base=base, missing_assets=missing,
        model_id=model_id, model_version=model_version,
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _resolve_contained(base: Path, filename: str) -> Path:
    candidate = (base / filename).resolve()
    if candidate.parent != base or candidate.name != filename:
        raise ValueError(f"Path traversal blocked: {filename}")
    return candidate


def _gate_payload(
    *,
    available: bool,
    assets_verified: bool,
    license_verified: bool,
    geometry_verified: bool,
    scientific_validation_passed: bool,
    code: str,
    message: str,
    boundary_notice: str,
    base: Path,
    missing_assets: list[str] | None = None,
    model_id: str | None = None,
    model_version: str | None = None,
    manifest_sha256: str | None = None,
) -> dict[str, object]:
    return {
        "gate_version": SOURCE_LOCALIZATION_GATE_VERSION,
        "available": available,
        "assets_verified": assets_verified,
        "license_verified": license_verified,
        "geometry_verified": geometry_verified,
        "scientific_validation_passed": scientific_validation_passed,
        "code": code,
        "message": message,
        "boundary_notice": boundary_notice,
        "model_id": model_id,
        "model_version": model_version,
        "manifest_sha256": manifest_sha256,
        "asset_dir": str(base),
        "missing_assets": missing_assets or [],
        "network_fetch_allowed": False,
    }


_GATE_CACHE: dict[str, tuple[tuple[tuple[str, str], ...], dict[str, object]]] = {}
_FAST_GATE_CACHE: dict[str, tuple[tuple[tuple[str, str], ...], dict[str, object]]] = {}
_GATE_CACHE_LOCK = threading.Lock()


def invalidate_source_model_gate_cache() -> None:
    """Clear both strict and fast source-model gate caches."""
    with _GATE_CACHE_LOCK:
        _GATE_CACHE.clear()
        _FAST_GATE_CACHE.clear()


def _fast_asset_signature(base: Path) -> tuple[tuple[str, str], ...]:
    """Use stat (size+mtime_ns) for large binaries and SHA-256 for small metadata files."""
    display = Path(__file__).resolve().parents[2] / "assets" / "topomap_3d" / "fsaverage_ico5_cortex_v1.npz"
    watched = [base / name for name in REQUIRED_FORWARD_ASSETS] + [display, display.with_suffix(".json")]
    signature: list[tuple[str, str]] = []
    for path in watched:
        try:
            if path.suffix.lower() in {".fif", ".npz"}:
                st = path.stat()
                signature.append((str(path), f"{st.st_size}:{st.st_mtime_ns}"))
            else:
                signature.append((str(path), _sha256_file(path)))
        except OSError:
            signature.append((str(path), "missing"))
    return tuple(signature)


def get_cached_source_model_gate_status(
    asset_dir: Path | str | None = None,
    *,
    force_refresh: bool = False,
) -> dict[str, object]:
    """Fast polling helper that avoids re-hashing 242 MB binaries when unchanged."""
    base = (
        Path(asset_dir).resolve()
        if asset_dir is not None
        else (Path(__file__).resolve().parents[2] / "assets" / "source_model").resolve()
    )
    cache_key = str(base)
    sig = _fast_asset_signature(base)
    if not force_refresh:
        with _GATE_CACHE_LOCK:
            cached = _FAST_GATE_CACHE.get(cache_key)
            if cached is not None and cached[0] == sig:
                return copy.deepcopy(cached[1])

    result = inspect_offline_source_model_assets(base)
    sig_after = _fast_asset_signature(base)
    if sig == sig_after:
        with _GATE_CACHE_LOCK:
            _FAST_GATE_CACHE[cache_key] = (sig_after, copy.deepcopy(result))
    return copy.deepcopy(result)


def _asset_signature(base: Path) -> tuple[tuple[str, str], ...]:
    """Fingerprint files by content; Windows ctime is only a creation timestamp."""
    display = Path(__file__).resolve().parents[2] / "assets" / "topomap_3d" / "fsaverage_ico5_cortex_v1.npz"
    watched = [base / name for name in REQUIRED_FORWARD_ASSETS] + [display, display.with_suffix(".json")]
    signature: list[tuple[str, str]] = []
    for path in watched:
        try:
            signature.append((str(path), _sha256_file(path)))
        except OSError:
            signature.append((str(path), "missing"))
    return tuple(signature)


def inspect_offline_source_model_assets(
    asset_dir: Path | str | None = None, *, allow_scoped_reuse: bool = True,
) -> dict[str, object]:
    """Check fixed offline assets and cache only against a full filesystem signature."""
    base = (
        Path(asset_dir).resolve()
        if asset_dir is not None
        else (Path(__file__).resolve().parents[2] / "assets" / "source_model").resolve()
    )
    cache_key = str(base)
    batch_gate = approved_batch_gate(base) if allow_scoped_reuse else None
    if batch_gate is not None and batch_gate[0] == _fast_asset_signature(base):
        return batch_gate[1]
    with _GATE_CACHE_LOCK:
        signature = _asset_signature(base)
        cached = _GATE_CACHE.get(cache_key)
        if cached is not None and cached[0] == signature:
            return copy.deepcopy(cached[1])
        result = _inspect_offline_source_model_assets(base, dict(signature))
        # Do not publish a result if files changed while hashes/geometry were read.
        if _asset_signature(base) != signature:
            result = _gate_payload(
                available=False, assets_verified=False, license_verified=False,
                geometry_verified=False, scientific_validation_passed=False,
                code="SOURCE_MODEL_ASSETS_CHANGED_DURING_VALIDATION",
                message="源定位资产在校验期间发生变化，已拒绝使用。",
                boundary_notice=TEMPLATE_BOUNDARY_NOTICE, base=base,
            )
        _GATE_CACHE[cache_key] = (signature, copy.deepcopy(result))
        return result


def _runtime_code_hashes_match(code_hashes: Mapping[str, object]) -> bool:
    """In non-frozen source runs, verify deployed solver/geometry match report hashes."""
    if getattr(sys, "frozen", False):
        return True
    normalized = {str(k).replace("\\", "/"): str(v).strip().lower() for k, v in code_hashes.items()}
    prim_dir = Path(__file__).resolve().parent
    required = {
        "backend/app/scientific/primitives/source_forward_inverse.py": prim_dir / "source_forward_inverse.py",
        "backend/app/scientific/primitives/source_geometry.py": prim_dir / "source_geometry.py",
    }
    for rel_key, path in required.items():
        if not path.is_file():
            return False
        expected = normalized.get(rel_key, "")
        if not expected or _sha256_file(path) != expected:
            return False
    return True


def _inspect_offline_source_model_assets(
    asset_dir: Path | str | None = None,
    content_hashes: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Authorize only exact release-pinned assets and independently checked evidence."""
    solver_module = sys.modules.get("app.scientific.primitives.source_forward_inverse")
    runtime_algorithm_version = str(
        getattr(solver_module, "SOURCE_LOCALIZATION_ALGORITHM_VERSION", APPROVED_SOURCE_ALGORITHM_VERSION)
    )

    base = (
        Path(asset_dir).resolve()
        if asset_dir is not None
        else (Path(__file__).resolve().parents[2] / "assets" / "source_model").resolve()
    )
    missing = [name for name in REQUIRED_FORWARD_ASSETS if not (base / name).is_file()]
    if missing:
        return _blocked("SOURCE_MODEL_ASSETS_UNAVAILABLE", "标准模板源定位离线资产未随应用打包，已按阶段 3 硬门槛禁止执行。", base, missing=missing)

    try:
        manifest: Mapping[str, object] = json.loads(
            _resolve_contained(base, "manifest.json").read_text(encoding="utf-8")
        )
        digests = manifest.get("sha256")
        if not isinstance(digests, Mapping):
            raise ValueError("missing sha256 map")
    except Exception:
        return _blocked("SOURCE_MODEL_MANIFEST_INVALID", "离线源定位资产清单无效或损坏。", base, missing=["manifest.json"])

    model_id = str(manifest.get("model_id", "")).strip() or None
    model_version = str(manifest.get("model_version", "")).strip() or None
    identity_ok = (
        model_id == APPROVED_SOURCE_MODEL_ID
        and model_version == APPROVED_SOURCE_MODEL_VERSION
        and manifest.get("mne_version") == APPROVED_MNE_VERSION
    )
    if not identity_ok:
        return _blocked("SOURCE_MODEL_APPROVAL_MISMATCH", "源定位模型身份与审核批准版本不匹配。", base, model_id=model_id, model_version=model_version)

    license_ok = bool(
        APPROVED_SOURCE_MODEL_LICENSE_REVIEWED
        and manifest.get("license_verified") is True
    )
    for name, approved_sha256 in APPROVED_ASSET_SHA256.items():
        try:
            expected = str(digests.get(name, "")).strip().lower()
            asset_path = _resolve_contained(base, name)
            actual = (content_hashes or {}).get(str(asset_path)) or _sha256_file(asset_path)
            if expected != approved_sha256 or actual != approved_sha256:
                return _blocked("SOURCE_MODEL_ASSET_HASH_MISMATCH", f"离线资产未匹配审核固定指纹：{name}", base, missing=[name], model_id=model_id, model_version=model_version)
        except Exception:
            return _blocked("SOURCE_MODEL_MANIFEST_INVALID", "离线源定位资产路径或清单无效。", base, missing=[name], model_id=model_id, model_version=model_version)
    license_ok = license_ok and str(digests.get("LICENSE_NOTICE.txt", "")).lower() == APPROVED_ASSET_SHA256["LICENSE_NOTICE.txt"]
    if getattr(sys, "frozen", False) and not license_ok:
        return _blocked("SOURCE_MODEL_LICENSE_REVIEW_REQUIRED", "资产许可文本已固定，但第三方数据再分发权尚未完成审核，禁止执行。", base, assets=True, model_id=model_id, model_version=model_version)

    if not (
        manifest.get("algorithm_version")
        == APPROVED_SOURCE_ALGORITHM_VERSION
        == runtime_algorithm_version
    ):
        return _blocked(
            "SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED",
            f"源定位算法版本与已批准证据不匹配。运行版本：{runtime_algorithm_version}，"
            f"批准版本：{APPROVED_SOURCE_ALGORITHM_VERSION}，清单版本：{manifest.get('algorithm_version')}",
            base, assets=True, license_ok=license_ok, model_id=model_id, model_version=model_version,
        )

    geom_meta = manifest.get("geometry")
    sizes_meta = manifest.get("sizes_bytes")
    try:
        geometry = validate_source_model_geometry(base)
        sizes_ok = (
            isinstance(sizes_meta, Mapping)
            and all(
                isinstance(sizes_meta.get(name), int) and sizes_meta.get(name) == _resolve_contained(base, name).stat().st_size
                for name in (*APPROVED_ASSET_SHA256.keys(), "validation_report.json")
            )
        )
        geom_ok = (
            sizes_ok
            and isinstance(geom_meta, Mapping)
            and geometry.get("display_surface_sha256") == APPROVED_DISPLAY_SURFACE_SHA256
            and geom_meta.get("geometry_verified") is True
            and geom_meta.get("vertex_mapping_id") == geometry.get("vertex_mapping_id")
            and geom_meta.get("display_surface_sha256") == geometry.get("display_surface_sha256")
        )
    except Exception:
        geom_ok = False

    sci_block = manifest.get("scientific_validation")
    sci_passed = False
    try:
        expected_report_sha = (
            str(sci_block.get("report_sha256", "")).strip().lower()
            if isinstance(sci_block, Mapping) else ""
        )
        report_path = _resolve_contained(base, "validation_report.json")
        if not isinstance(sci_block, Mapping) or sci_block.get("report_file") != "validation_report.json":
            raise ValueError("unexpected report path")
        actual_report_sha = (content_hashes or {}).get(str(report_path)) or _sha256_file(report_path)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report_assets = report.get("asset_sha256")
        checks = report.get("checks")
        required_checks = report.get("required_checks")
        seeds = report.get("seeds")
        code_hashes = report.get("validation_code_sha256")
        case_count = report.get("case_count")
        sci_passed = (
            bool(APPROVED_VALIDATION_REPORT_SHA256)
            and isinstance(sci_block, Mapping)
            and sci_block.get("passed") is True
            and expected_report_sha == APPROVED_VALIDATION_REPORT_SHA256
            and actual_report_sha == APPROVED_VALIDATION_REPORT_SHA256
            and report.get("validation_profile") == APPROVED_VALIDATION_PROFILE
            and report.get("algorithm_version") == APPROVED_SOURCE_ALGORITHM_VERSION
            and report.get("model_id") == APPROVED_SOURCE_MODEL_ID
            and report.get("mne_version") == mne.__version__ == APPROVED_MNE_VERSION
            and report.get("validation_complete") is True
            and report.get("approval_eligible") is True
            and report.get("numeric_checks_passed") is True
            and report.get("overall_passed") is True
            and report.get("coverage_gaps") == []
            and isinstance(report.get("source_revision"), str)
            and report.get("source_revision") not in {"", "unavailable"}
            and isinstance(code_hashes, Mapping)
            and bool(code_hashes)
            and all(
                isinstance(value, str) and len(value) == 64
                and all(ch in "0123456789abcdef" for ch in value.lower())
                for value in code_hashes.values()
            )
            and _runtime_code_hashes_match(code_hashes)
            and required_checks == list(APPROVED_REQUIRED_VALIDATION_CHECKS)
            and isinstance(checks, Mapping)
            and all(checks.get(key) is True for key in APPROVED_REQUIRED_VALIDATION_CHECKS)
            and isinstance(report_assets, Mapping)
            and all(
                str(report_assets.get(name, "")).strip().lower() == digest
                for name, digest in APPROVED_ASSET_SHA256.items() if name.endswith(".fif")
            )
            and isinstance(seeds, list)
            and len({int(seed) for seed in seeds}) >= APPROVED_MIN_VALIDATION_SEEDS
            and report.get("seed_count") == len(set(int(seed) for seed in seeds))
            and isinstance(case_count, int)
            and case_count >= APPROVED_MIN_VALIDATION_CASES
        )
    except Exception:
        sci_passed = False

    if not sci_passed or not geom_ok:
        return _gate_payload(
            available=False,
            assets_verified=True,
            license_verified=license_ok,
            geometry_verified=geom_ok,
            scientific_validation_passed=False,
            code="SOURCE_MODEL_SCIENTIFIC_VALIDATION_REQUIRED",
            message=(
                "模型几何、顶点映射或文件大小校验失败，禁止执行。"
                if not geom_ok
                else "仿真报告未匹配批准摘要、运行代码或验证门槛，禁止执行。"
            ),
            boundary_notice=TEMPLATE_BOUNDARY_NOTICE,
            base=base,
            model_id=model_id,
            model_version=model_version,
        )

    manifest_path = _resolve_contained(base, "manifest.json")
    manifest_sha = (content_hashes or {}).get(str(manifest_path)) or _sha256_file(manifest_path)
    return _gate_payload(
        available=True,
        assets_verified=True,
        license_verified=license_ok,
        geometry_verified=True,
        scientific_validation_passed=True,
        code="SOURCE_MODEL_READY",
        message="标准模板源定位资产、几何和经批准的科研验证证据已通过。",
        boundary_notice=TEMPLATE_VALIDATED_NOTICE,
        base=base,
        model_id=model_id,
        model_version=model_version,
        manifest_sha256=manifest_sha,
    )
