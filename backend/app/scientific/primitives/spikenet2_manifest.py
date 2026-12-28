"""Manifest schema validation and file containment helpers for SpikeNet2 external assets."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any

from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_CONTRACT_VERSION,
    SPIKENET2_TRIAL_STEP_SAMPLES,
    SPIKENET2_CANDIDATE_RULES_VERSION,
    SPIKENET2_QUALITY_RULES_VERSION,
    SPIKENET2_EQUIVALENCE_MAX_ABS_TOL,
    SPIKENET2_MODEL_SCHEMA_VERSION,
    SPIKENET2_MODEL_SFREQ_HZ,
    SPIKENET2_WINDOW_SAMPLES,
    SpikeNet2ModelStatus,
)

MANIFEST_FILENAME = "manifest.json"
_HEX64_RE = re.compile(r"^[a-f0-9]{64}$")
_ALLOWED_MANIFEST_KEYS = frozenset({
    "schema_version", "model_id", "model_version", "contract_version",
    "quality_rules_version", "candidate_rules_version", "source_repo",
    "source_license", "local_research_approved", "redistribution_allowed",
    "source_ckpt_filename", "source_ckpt_sha256", "onnx_filename",
    "onnx_sha256", "onnx_opset", "input_name", "output_name",
    "input_shape", "output_shape", "sfreq_hz", "window_samples",
    "default_step_samples", "output_is_sigmoid", "equivalence_verified",
    "equivalence_max_abs_diff", "equivalence_tolerance",
    "self_test_seed", "self_test_expected_score", "conversion_environment",
})
_REQUIRED_MANIFEST_KEYS = _ALLOWED_MANIFEST_KEYS - {"conversion_environment"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def resolve_contained(base_dir: Path, filename: str) -> Path | None:
    if not filename or "/" in filename or "\\" in filename or filename in {".", ".."}:
        return None
    candidate = (base_dir / filename).resolve()
    if candidate.parent != base_dir or candidate.name != filename:
        return None
    return candidate


def validate_manifest_dict(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("manifest.json must be a JSON object.")
    extra = sorted(set(raw) - _ALLOWED_MANIFEST_KEYS)
    if extra:
        raise ValueError(f"Unexpected manifest fields: {extra}")
    missing = sorted(_REQUIRED_MANIFEST_KEYS - set(raw))
    if missing:
        raise ValueError(f"Missing required manifest fields: {missing}")
    if raw["schema_version"] != SPIKENET2_MODEL_SCHEMA_VERSION:
        raise ValueError(f"Unsupported schema_version: {raw['schema_version']!r}")
    for key in ("source_ckpt_sha256", "onnx_sha256"):
        if not isinstance(raw[key], str) or not _HEX64_RE.match(raw[key]):
            raise ValueError(f"Invalid SHA-256 hex for {key}: {raw[key]!r}")
    if raw["sfreq_hz"] != SPIKENET2_MODEL_SFREQ_HZ or raw["window_samples"] != SPIKENET2_WINDOW_SAMPLES:
        raise ValueError("Manifest sfreq_hz and window_samples must both be 128.")
    if (raw["input_shape"] != ["batch", 37, 128] or raw["output_shape"] != ["batch", 1]
            or raw["default_step_samples"] != SPIKENET2_TRIAL_STEP_SAMPLES
            or raw["candidate_rules_version"] != SPIKENET2_CANDIDATE_RULES_VERSION
            or raw["quality_rules_version"] != SPIKENET2_QUALITY_RULES_VERSION):
        raise ValueError("Model shape, stride or rules mismatch.")
    if not all(math.isfinite(float(raw[k])) for k in ("equivalence_max_abs_diff", "equivalence_tolerance")):
        raise ValueError("Non-finite verification evidence.")
    if raw["output_is_sigmoid"] is not True:
        raise ValueError("Manifest output_is_sigmoid must be true.")
    for key in ("local_research_approved", "redistribution_allowed", "equivalence_verified"):
        if not isinstance(raw[key], bool):
            raise ValueError(f"{key} must be a boolean.")
    if float(raw["equivalence_max_abs_diff"]) < 0.0 or float(raw["equivalence_tolerance"]) <= 0.0:
        raise ValueError("Invalid equivalence_max_abs_diff or equivalence_tolerance.")
    if not (0.0 <= float(raw["self_test_expected_score"]) <= 1.0):
        raise ValueError("self_test_expected_score must be in [0, 1].")
    if not isinstance(raw["self_test_seed"], int):
        raise ValueError("self_test_seed must be an integer.")
    if not isinstance(raw["onnx_opset"], int) or not (11 <= raw["onnx_opset"] <= 22):
        raise ValueError("onnx_opset must be an integer in [11, 22].")
    return raw


def build_model_status(
    *,
    available: bool,
    code: str,
    message: str,
    model_dir: Path,
    manifest: dict[str, Any] | None = None,
    onnx_sha256: str | None = None,
    manifest_sha256: str | None = None,
    ort_version: str | None = None,
    self_test_passed: bool = False,
) -> SpikeNet2ModelStatus:
    return SpikeNet2ModelStatus(
        available=available,
        code=code,
        message=message,
        contract_version=str(manifest["contract_version"]) if manifest else SPIKENET2_CONTRACT_VERSION,
        model_id=str(manifest["model_id"]) if manifest else None,
        model_version=str(manifest["model_version"]) if manifest else None,
        onnx_sha256=onnx_sha256,
        source_ckpt_sha256=str(manifest["source_ckpt_sha256"]) if manifest else None,
        manifest_sha256=manifest_sha256,
        onnxruntime_version=ort_version,
        local_research_approved=bool(manifest["local_research_approved"]) if manifest else False,
        redistribution_allowed=bool(manifest["redistribution_allowed"]) if manifest else False,
        self_test_passed=self_test_passed,
        model_dir=str(model_dir),
    )


def load_and_verify_manifest(
    base_dir: Path,
) -> tuple[dict[str, Any] | None, str | None, SpikeNet2ModelStatus | None]:
    if not base_dir.is_dir():
        return None, None, build_model_status(
            available=False,
            code="SPIKENET2_MODEL_MISSING",
            message=f"未找到 SpikeNet2 外置模型目录：{base_dir}（禁止自动下载）。",
            model_dir=base_dir,
        )
    manifest_path = resolve_contained(base_dir, MANIFEST_FILENAME)
    if manifest_path is None or not manifest_path.is_file():
        return None, None, build_model_status(
            available=False,
            code="SPIKENET2_MODEL_MISSING",
            message=f"未找到 SpikeNet2 模型清单文件：{base_dir / MANIFEST_FILENAME}。",
            model_dir=base_dir,
        )
    manifest_sha = sha256_file(manifest_path)
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        manifest = validate_manifest_dict(raw)
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
        return None, manifest_sha, build_model_status(
            available=False,
            code="SPIKENET2_MANIFEST_INVALID",
            message=f"SpikeNet2 模型清单校验失败：{exc}",
            model_dir=base_dir,
            manifest_sha256=manifest_sha,
        )
    if manifest["contract_version"] != SPIKENET2_CONTRACT_VERSION:
        return None, manifest_sha, build_model_status(
            available=False,
            code="SPIKENET2_CONTRACT_VERSION_MISMATCH",
            message=f"模型契约版本不匹配：{manifest['contract_version']} != {SPIKENET2_CONTRACT_VERSION}。",
            model_dir=base_dir,
            manifest=manifest,
            manifest_sha256=manifest_sha,
        )
    if not manifest["local_research_approved"]:
        return None, manifest_sha, build_model_status(
            available=False,
            code="SPIKENET2_RESEARCH_APPROVAL_REQUIRED",
            message="该 SpikeNet2 模型尚未获得本机科研运行批准。",
            model_dir=base_dir,
            manifest=manifest,
            manifest_sha256=manifest_sha,
        )
    tol = min(float(manifest["equivalence_tolerance"]), SPIKENET2_EQUIVALENCE_MAX_ABS_TOL)
    if not manifest["equivalence_verified"] or float(manifest["equivalence_max_abs_diff"]) > tol:
        return None, manifest_sha, build_model_status(
            available=False,
            code="SPIKENET2_EQUIVALENCE_UNVERIFIED",
            message=(
                f"ONNX 数值等价验收未通过（verified={manifest['equivalence_verified']}, "
                f"max_abs_diff={manifest['equivalence_max_abs_diff']}, tol={tol}）。"
            ),
            model_dir=base_dir,
            manifest=manifest,
            manifest_sha256=manifest_sha,
        )
    return manifest, manifest_sha, None
