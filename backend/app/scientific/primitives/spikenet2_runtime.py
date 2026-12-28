"""External-asset verification gate and cached ONNX Runtime CPU engine for SpikeNet2.

Production backend uses ONLY ``onnxruntime`` (CPUExecutionProvider). Zero PyTorch imports.
Never downloads assets from the network and never mutates the external model directory.
"""

from __future__ import annotations

import os
from pathlib import Path
from threading import Lock
from typing import Any

import numpy as np

from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_EQUIVALENCE_MAX_ABS_TOL,
    SPIKENET2_MODEL_SFREQ_HZ,
    SPIKENET2_WINDOW_SAMPLES,
    SpikeNet2ModelStatus,
)
from app.scientific.primitives.spikenet2_input import preprocess_spikenet2_window
from app.scientific.primitives.spikenet2_manifest import (
    build_model_status,
    load_and_verify_manifest,
    resolve_contained,
    sha256_file,
)

_ENV_MODEL_DIR = "BRAIN_SPIKENET2_MODEL_DIR"
_ENV_STORAGE_ROOT = "BRAIN_STORAGE_ROOT"
_CACHE_LOCK = Lock()
_SESSION_CACHE: dict[tuple[str, str, str], tuple[Any, dict[str, Any], SpikeNet2ModelStatus]] = {}


def _default_storage_root() -> Path:
    env = os.environ.get(_ENV_STORAGE_ROOT)
    if env and env.strip():
        return Path(env.strip())
    return Path(__file__).resolve().parents[4] / "storage"


def resolve_spikenet2_model_dir(model_dir: Path | None = None) -> Path:
    """Resolve the external SpikeNet2 asset directory without touching the repository."""
    if model_dir is not None:
        return Path(model_dir).resolve()
    env = os.environ.get(_ENV_MODEL_DIR)
    if env and env.strip():
        return Path(env.strip()).resolve()
    return (_default_storage_root() / "models" / "spikenet2").resolve()


def _build_self_test_probe(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(SPIKENET2_WINDOW_SAMPLES, dtype=np.float64) / SPIKENET2_MODEL_SFREQ_HZ
    mono = 60.0 * np.sin(2.0 * np.pi * 10.0 * t)[None, :] + rng.normal(0.0, 15.0, size=(19, 128))
    res = preprocess_spikenet2_window(mono)
    if not res.is_valid or res.tensor_f32 is None:
        raise RuntimeError(f"SpikeNet2 self-test probe invalid: {res.invalid_reason}")
    return np.expand_dims(res.tensor_f32, axis=0)


def _create_verified_session(
    base_dir: Path,
    manifest: dict[str, Any],
    manifest_sha: str,
    actual_sha: str,
    onnx_path: Path,
) -> tuple[Any | None, SpikeNet2ModelStatus]:
    try:
        import onnxruntime as ort
    except Exception as exc:
        return None, build_model_status(
            available=False,
            code="SPIKENET2_SELF_TEST_FAILED",
            message=f"无法导入 onnxruntime：{exc}",
            model_dir=base_dir,
            manifest=manifest,
            onnx_sha256=actual_sha,
            manifest_sha256=manifest_sha,
        )

    ort_version = str(getattr(ort, "__version__", "unknown"))
    input_name = str(manifest["input_name"])
    output_name = str(manifest["output_name"])
    try:
        session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        inputs = session.get_inputs()
        outputs = session.get_outputs()
        if len(inputs) != 1 or inputs[0].name != input_name or list(inputs[0].shape[1:]) != [37, 128]:
            raise ValueError(f"Unexpected input metadata: {[(i.name, i.shape) for i in inputs]}")
        if len(outputs) != 1 or outputs[0].name != output_name or list(outputs[0].shape[1:]) != [1]:
            raise ValueError(f"Unexpected output metadata: {[(o.name, o.shape) for o in outputs]}")

        probe = _build_self_test_probe(int(manifest["self_test_seed"]))
        out_arr = np.asarray(session.run([output_name], {input_name: probe})[0], dtype=np.float64)
        if out_arr.shape != (1, 1) or not np.all(np.isfinite(out_arr)):
            raise ValueError(f"Invalid self-test output shape or non-finite value: {out_arr}")
        score = float(out_arr[0, 0])
        if not (0.0 <= score <= 1.0):
            raise ValueError(f"Self-test score outside [0, 1]: {score}")
        tol = min(float(manifest["equivalence_tolerance"]), SPIKENET2_EQUIVALENCE_MAX_ABS_TOL)
        expected = float(manifest["self_test_expected_score"])
        if abs(score - expected) > tol:
            raise ValueError(
                f"Self-test score mismatch: got {score:.8f}, expected {expected:.8f} (tol={tol})."
            )
    except Exception as exc:
        return None, build_model_status(
            available=False,
            code="SPIKENET2_SELF_TEST_FAILED",
            message=f"SpikeNet2 ONNX 运行时自检失败：{exc}",
            model_dir=base_dir,
            manifest=manifest,
            onnx_sha256=actual_sha,
            manifest_sha256=manifest_sha,
            ort_version=ort_version,
        )

    return session, build_model_status(
        available=True,
        code="SPIKENET2_READY",
        message="SpikeNet2 外置 ONNX 模型已通过完整性、授权与 CPU 自检。",
        model_dir=base_dir,
        manifest=manifest,
        onnx_sha256=actual_sha,
        manifest_sha256=manifest_sha,
        ort_version=ort_version,
        self_test_passed=True,
    )


def reset_spikenet2_runtime_cache() -> None:
    """Release cached ONNX Runtime sessions (for shutdown or tests)."""
    with _CACHE_LOCK:
        _SESSION_CACHE.clear()


def _verify_onnx_file(
    base_dir: Path,
    manifest: dict[str, Any],
    manifest_sha: str,
) -> tuple[Path | None, str | None, SpikeNet2ModelStatus | None]:
    onnx_path = resolve_contained(base_dir, str(manifest["onnx_filename"]))
    if onnx_path is None or not onnx_path.is_file():
        return None, None, build_model_status(
            available=False,
            code="SPIKENET2_MODEL_MISSING",
            message=f"缺少或非法 ONNX 模型文件路径：{manifest['onnx_filename']}。",
            model_dir=base_dir,
            manifest=manifest,
            manifest_sha256=manifest_sha,
        )
    actual_sha = sha256_file(onnx_path)
    if actual_sha != manifest["onnx_sha256"]:
        return None, actual_sha, build_model_status(
            available=False,
            code="SPIKENET2_ASSET_HASH_MISMATCH",
            message="ONNX 模型文件 SHA-256 与清单不一致，可能已被修改或损坏。",
            model_dir=base_dir,
            manifest=manifest,
            onnx_sha256=actual_sha,
            manifest_sha256=manifest_sha,
        )
    return onnx_path, actual_sha, None


def _get_or_load_entry(
    model_dir: Path | None = None,
) -> tuple[Any | None, dict[str, Any] | None, SpikeNet2ModelStatus]:
    base_dir = resolve_spikenet2_model_dir(model_dir)
    manifest, manifest_sha, error_status = load_and_verify_manifest(base_dir)
    if error_status is not None or manifest is None or manifest_sha is None:
        return None, None, error_status  # type: ignore[return-value]
    onnx_path, actual_sha, file_err = _verify_onnx_file(base_dir, manifest, manifest_sha)
    if file_err is not None or onnx_path is None or actual_sha is None:
        return None, manifest, file_err  # type: ignore[return-value]

    cache_key = (str(base_dir), manifest_sha, actual_sha)
    with _CACHE_LOCK:
        cached = _SESSION_CACHE.get(cache_key)
        if cached is not None:
            return cached
        session, status = _create_verified_session(base_dir, manifest, manifest_sha, actual_sha, onnx_path)
        if session is not None and status.available:
            _SESSION_CACHE[cache_key] = (session, manifest, status)
        return session, manifest, status


def inspect_spikenet2_model(
    model_dir: Path | None = None,
    *,
    run_self_test: bool = True,
) -> SpikeNet2ModelStatus:
    """Inspect external model availability, integrity, approval, and optional CPU self-test."""
    if not run_self_test:
        base_dir = resolve_spikenet2_model_dir(model_dir)
        manifest, manifest_sha, error_status = load_and_verify_manifest(base_dir)
        if error_status is not None or manifest is None or manifest_sha is None:
            return error_status  # type: ignore[return-value]
        _, actual_sha, file_err = _verify_onnx_file(base_dir, manifest, manifest_sha)
        if file_err is not None or actual_sha is None:
            return file_err  # type: ignore[return-value]
        return build_model_status(
            available=True,
            code="SPIKENET2_ASSETS_VERIFIED",
            message="SpikeNet2 清单与文件摘要已通过校验（未执行运行时自检）。",
            model_dir=base_dir,
            manifest=manifest,
            onnx_sha256=actual_sha,
            manifest_sha256=manifest_sha,
            self_test_passed=False,
        )
    _, _, status = _get_or_load_entry(model_dir)
    return status


class SpikeNet2OnnxEngine:
    """Thread-safe wrapper over the verified, cached ONNX Runtime CPU session."""

    def __init__(self, model_dir: Path | None = None) -> None:
        session, manifest, status = _get_or_load_entry(model_dir)
        if session is None or manifest is None or not status.available:
            raise RuntimeError(f"{status.code}: {status.message}")
        self._session = session
        self.manifest = manifest
        self.status = status

    def predict_batch(self, windows_f32: np.ndarray) -> np.ndarray:
        """Run CPU inference on float32 [B, 37, 128] windows, returning float64 [B] scores."""
        arr = np.asarray(windows_f32)
        if arr.dtype != np.float32:
            raise ValueError(f"Expected float32 input batch, got {arr.dtype}.")
        if arr.ndim != 3 or arr.shape[1:] != (37, SPIKENET2_WINDOW_SAMPLES):
            raise ValueError(f"Expected shape (B, 37, {SPIKENET2_WINDOW_SAMPLES}), got {arr.shape}.")
        if arr.shape[0] == 0:
            return np.empty((0,), dtype=np.float64)
        if not np.all(np.isfinite(arr)):
            raise ValueError("Input batch contains non-finite values.")
        raw_out = self._session.run([str(self.manifest["output_name"])], {str(self.manifest["input_name"]): arr})[0]
        scores = np.asarray(raw_out, dtype=np.float64)
        if scores.shape != (arr.shape[0], 1) or not np.all(np.isfinite(scores)):
            raise RuntimeError(f"Invalid ONNX output shape or non-finite values: {scores.shape}")
        if float(scores.min()) < 0.0 or float(scores.max()) > 1.0:
            raise RuntimeError("ONNX output outside [0, 1]; expected sigmoid probability.")
        return scores[:, 0].copy()
