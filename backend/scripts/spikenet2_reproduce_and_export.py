"""Isolated offline SpikeNet2 PyTorch reproduction, preprocessing parity, and ONNX export.

Run ONLY with ``.tmp/spikenet2-repro-venv/Scripts/python.exe``.
Never installs PyTorch into ``backend/.venv`` and never modifies user files under ``下载/``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
from pathlib import Path
import platform
import struct
import sys
import numpy as np
from scipy.signal import butter, iirnotch, resample_poly, sosfiltfilt, filtfilt

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))


def _load_module(module_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(module_name, str(file_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Failed to load module from {file_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_contracts = _load_module(
    "app.scientific.contracts.spikenet2_ied",
    REPO_ROOT / "backend" / "app" / "scientific" / "contracts" / "spikenet2_ied.py",
)
SPIKENET2_CANDIDATE_RULES_VERSION = _contracts.SPIKENET2_CANDIDATE_RULES_VERSION
SPIKENET2_CONTRACT_VERSION = _contracts.SPIKENET2_CONTRACT_VERSION
SPIKENET2_EQUIVALENCE_MAX_ABS_TOL = _contracts.SPIKENET2_EQUIVALENCE_MAX_ABS_TOL
SPIKENET2_MODEL_SCHEMA_VERSION = _contracts.SPIKENET2_MODEL_SCHEMA_VERSION
SPIKENET2_MODEL_SFREQ_HZ = _contracts.SPIKENET2_MODEL_SFREQ_HZ
SPIKENET2_MONO_19_CHANNELS = _contracts.SPIKENET2_MONO_19_CHANNELS
SPIKENET2_QUALITY_RULES_VERSION = _contracts.SPIKENET2_QUALITY_RULES_VERSION
SPIKENET2_TRIAL_STEP_SAMPLES = _contracts.SPIKENET2_TRIAL_STEP_SAMPLES
SPIKENET2_WINDOW_SAMPLES = _contracts.SPIKENET2_WINDOW_SAMPLES

_input_mod = _load_module(
    "spikenet2_input_direct",
    REPO_ROOT / "backend" / "app" / "scientific" / "primitives" / "spikenet2_input.py",
)
preprocess_spikenet2_window = _input_mod.preprocess_spikenet2_window
resolve_spikenet2_19_channels = _input_mod.resolve_spikenet2_19_channels
volts_to_microvolts_once = _input_mod.volts_to_microvolts_once

EXPECTED_CKPT_SHA256 = "b709ff3be2ce964895dff2f5b8f33c6961477457481c027db2aa55bdeb20545c"
SOURCE_DIR = REPO_ROOT / "下载" / "spikenet2_weights"
CKPT_PATH = SOURCE_DIR / "new_weights.ckpt"
UPSTREAM_REPO = SOURCE_DIR / "SpikeNet2"
MODEL_OUT_DIR = REPO_ROOT / "storage" / "models" / "spikenet2"
ONNX_FILENAME = "spikenet2_v1.onnx"
ONNX_OUT_PATH = MODEL_OUT_DIR / ONNX_FILENAME
MANIFEST_OUT_PATH = MODEL_OUT_DIR / "manifest.json"
ARTIFACTS_DIR = REPO_ROOT / ".artifacts" / "spikenet2-repro"
REAL_RECORDING_DIR = Path(r"D:\AI\Data\实验\recordings\20261001-165105_8e0c630a60d14913ae9f5c60d7b23edf")
SELF_TEST_SEED = 20261228
CANDIDATE_THRESHOLD = 0.5


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _load_upstream_net1d_and_weights():
    import torch

    ckpt_sha = _sha256_file(CKPT_PATH)
    if ckpt_sha != EXPECTED_CKPT_SHA256:
        raise RuntimeError(f"Checkpoint SHA-256 mismatch: {ckpt_sha} != {EXPECTED_CKPT_SHA256}")

    import types
    if "matplotlib" not in sys.modules:
        fake_mpl = types.ModuleType("matplotlib")
        fake_plt = types.ModuleType("matplotlib.pyplot")
        fake_mpl.pyplot = fake_plt  # type: ignore[attr-defined]
        sys.modules["matplotlib"] = fake_mpl
        sys.modules["matplotlib.pyplot"] = fake_plt

    net1d_mod = _load_module("spikenet2_upstream_net1d", UPSTREAM_REPO / "sleeplib" / "Resnet_15" / "net1d.py")
    model = net1d_mod.Net1D(
        in_channels=37,
        base_filters=64,
        ratio=1,
        filter_list=[64, 160, 160, 400, 400, 1024, 1024],
        m_blocks_list=[2, 2, 2, 3, 3, 4, 4],
        kernel_size=16,
        stride=2,
        groups_width=16,
        verbose=False,
        use_bn=True,
        use_do=True,
        return_softmax=False,
        n_classes=1,
    )

    load_mode = "weights_only=True"
    checkpoint = torch.load(str(CKPT_PATH), map_location="cpu", weights_only=True)

    if not isinstance(checkpoint, dict) or "state_dict" not in checkpoint:
        raise RuntimeError("Checkpoint missing state_dict dictionary.")
    raw_sd = checkpoint["state_dict"]
    clean_sd = {}
    for key, val in raw_sd.items():
        if key.startswith("model."):
            clean_sd[key[len("model."):]] = val
        else:
            clean_sd[key] = val

    incompatible = model.load_state_dict(clean_sd, strict=True)
    if incompatible.missing_keys or incompatible.unexpected_keys:
        raise RuntimeError(f"State dict mismatch: {incompatible}")

    first_w_shape = tuple(model.first_conv.conv.weight.shape)
    if first_w_shape != (64, 37, 16):
        raise RuntimeError(f"Unexpected first conv weight shape: {first_w_shape}")

    model.eval()
    return model, ckpt_sha, load_mode, len(clean_sd), first_w_shape


def _build_self_test_probe(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(SPIKENET2_WINDOW_SAMPLES, dtype=np.float64) / SPIKENET2_MODEL_SFREQ_HZ
    mono = 60.0 * np.sin(2.0 * np.pi * 10.0 * t)[None, :] + rng.normal(0.0, 15.0, size=(19, 128))
    res = preprocess_spikenet2_window(mono)
    assert res.is_valid and res.tensor_f32 is not None
    return res.tensor_f32


_WPF_HEADER = struct.Struct("<qiiq")


def _read_wpf_recording_19ch_uv(rec_dir: Path, max_seconds: float = 65.0) -> tuple[np.ndarray, float] | None:
    manifest_path = rec_dir / "manifest.json"
    if not manifest_path.is_file():
        return None
    manifest = json.loads(manifest_path.read_text("utf-8-sig"))
    sfreq = float(manifest.get("SamplingRateHz") or manifest.get("sampling_rate_hz") or 0.0)
    channels_meta = manifest.get("Channels") or manifest.get("channels") or []
    if sfreq <= 0 or not channels_meta:
        return None
    ch_names = [str(c.get("Label") or c.get("label") or "") for c in channels_meta]
    unit_map = {
        str(c.get("Label") or c.get("label") or ""): str(c.get("Unit") or c.get("unit") or "")
        for c in channels_meta
        if c.get("Label") or c.get("label")
    }
    mapping, issues = resolve_spikenet2_19_channels(ch_names, unit_by_channel=unit_map)
    if mapping is None or issues:
        print(f"Real recording ineligible for 19-ch probe: {issues}")
        return None

    target_samples = int(sfreq * max_seconds)
    n_ch = len(ch_names)
    chunks: list[np.ndarray] = []
    collected = 0
    for bin_path in sorted(rec_dir.glob("samples-*.bin")):
        with bin_path.open("rb") as fh:
            while collected < target_samples:
                header = fh.read(_WPF_HEADER.size)
                if not header or len(header) != _WPF_HEADER.size:
                    break
                _, count, actual_channels, _ = _WPF_HEADER.unpack(header)
                if count <= 0 or actual_channels != n_ch:
                    raise RuntimeError(f"Unexpected WPF chunk header in {bin_path.name}: count={count}, ch={actual_channels}")
                payload_bytes = count * actual_channels * 8
                raw = np.frombuffer(fh.read(payload_bytes), dtype="<f8").reshape(count, actual_channels)
                take = min(count, target_samples - collected)
                chunks.append(raw[:take, list(mapping.source_indices)].copy())
                collected += take
        if collected >= target_samples:
            break

    if not chunks:
        return None
    volts = np.concatenate(chunks, axis=0).T.astype(np.float64, copy=False)
    microvolts = volts_to_microvolts_once(volts)
    print(f"Loaded real WPF recording: shape={microvolts.shape}, sfreq={sfreq} Hz, excluded={len(mapping.excluded_channels)}")
    return microvolts, sfreq


def _resample_to_128(mono_19_uv: np.ndarray, sfreq_hz: float) -> np.ndarray:
    if abs(sfreq_hz - SPIKENET2_MODEL_SFREQ_HZ) < 1e-6:
        return mono_19_uv
    up = int(round(SPIKENET2_MODEL_SFREQ_HZ))
    down = int(round(sfreq_hz))
    g = math.gcd(up, down)
    return resample_poly(mono_19_uv, up // g, down // g, axis=-1, padtype="edge")


def _run_preprocess_parity(real_128_uv: np.ndarray | None) -> dict[str, object]:
    montages_mod = _load_module("spikenet2_upstream_montages", UPSTREAM_REPO / "sleeplib" / "montages.py")
    transforms_mod = _load_module("spikenet2_upstream_transforms", UPSTREAM_REPO / "sleeplib" / "transforms.py")
    upstream_montage = montages_mod.CDAC_combine_montage()
    upstream_ext = transforms_mod.extremes_remover(signal_max=2000, signal_min=20)

    def upstream_preprocess(mono_19_uv: np.ndarray) -> np.ndarray:
        sig = upstream_montage(mono_19_uv.copy())
        sig = upstream_ext(sig)
        sig = sig / (np.quantile(np.abs(sig), q=0.95, method="linear", axis=-1, keepdims=True) + 1e-8)
        return sig.astype(np.float32)

    rng = np.random.default_rng(101)
    t = np.arange(128, dtype=np.float64) / 128.0
    phases = np.linspace(0.0, 2.0 * np.pi, 19, endpoint=False)[:, None]
    cases: dict[str, np.ndarray] = {
        "synthetic_alpha_60uv": 60.0 * np.sin(2 * np.pi * 10 * t)[None, :] + rng.normal(0, 10.0, (19, 128)),
        "weak_25uv_pp": 22.0 * np.sin(2 * np.pi * 8 * t[None, :] + phases),
        "artifact_mixed_2500uv": rng.normal(0, 30.0, (19, 128)),
    }
    cases["artifact_mixed_2500uv"][0, 40] = 1500.0
    cases["artifact_mixed_2500uv"][0, 41] = -1500.0
    cases["artifact_mixed_2500uv"][5, :] = 1.0  # < 20 µV pp suppressed

    # Shuffled input check
    perm = rng.permutation(19)
    shuffled_names = [SPIKENET2_MONO_19_CHANNELS[i] for i in perm]
    mapping, issues = resolve_spikenet2_19_channels(shuffled_names)
    assert mapping is not None and not issues
    orig = cases["synthetic_alpha_60uv"]
    unshuffled = orig[perm][list(mapping.source_indices)]
    cases["shuffled_reordered"] = unshuffled

    if real_128_uv is not None and real_128_uv.shape[1] >= 128:
        cases["real_wpfa_win0"] = real_128_uv[:, :128]

    max_diffs: dict[str, float] = {}
    for name, mono in cases.items():
        ours = preprocess_spikenet2_window(mono)
        ref = upstream_preprocess(mono)
        assert ours.is_valid and ours.tensor_f32 is not None, f"Case {name} unexpectedly invalid: {ours.invalid_reason}"
        diff = float(np.max(np.abs(ours.tensor_f32 - ref)))
        max_diffs[name] = diff
        if diff > 1e-7:
            raise RuntimeError(f"Preprocessing parity failed on {name}: max_abs_diff={diff}")
    print("PREPROCESS_PARITY_PASS", json.dumps(max_diffs))
    return max_diffs


def _build_inference_batches(real_128_uv: np.ndarray | None) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    rng = np.random.default_rng(SELF_TEST_SEED + 7)
    t = np.arange(128, dtype=np.float64) / 128.0

    def _make_batch(n: int, amp: float = 55.0) -> np.ndarray:
        out = []
        for i in range(n):
            mono = amp * np.sin(2 * np.pi * (4.0 + i * 0.5) * t)[None, :] + rng.normal(0.0, 12.0, (19, 128))
            res = preprocess_spikenet2_window(mono)
            assert res.is_valid and res.tensor_f32 is not None
            out.append(res.tensor_f32)
        return np.stack(out, axis=0)

    phases = np.linspace(0.0, 2.0 * np.pi, 19, endpoint=False)[:, None]
    batches: dict[str, np.ndarray] = {
        "self_test_b1": _build_self_test_probe(SELF_TEST_SEED)[None, :, :],
        "multi_b8": _make_batch(8),
        "multi_b32": _make_batch(32),
        "tail_b3": _make_batch(3),
        "weak_25uv_b1": preprocess_spikenet2_window(22.0 * np.sin(2 * np.pi * 8 * t[None, :] + phases)).tensor_f32[None, :, :],
    }

    art_mono = rng.normal(0.0, 25.0, (19, 128))
    art_mono[0, 10] = 1800.0
    art_mono[0, 11] = -1800.0
    art_mono[4, :] = 0.5
    art_res = preprocess_spikenet2_window(art_mono)
    assert art_res.is_valid and art_res.tensor_f32 is not None
    batches["partial_artifact_b1"] = art_res.tensor_f32[None, :, :]

    extra_real: dict[str, np.ndarray] = {}
    if real_128_uv is not None and real_128_uv.shape[1] >= 60 * 128:
        raw_wins = []
        for w in range(60):
            res = preprocess_spikenet2_window(real_128_uv[:, w * 128:(w + 1) * 128])
            if res.is_valid and res.tensor_f32 is not None:
                raw_wins.append(res.tensor_f32)
        if raw_wins:
            batches["real_wpfa_raw_resampled"] = np.stack(raw_wins, axis=0)

        # Also compare 0.5-40 Hz bandpass + 50 Hz notch strictly as an informational diagnostic.
        sos = butter(4, [0.5, 40.0], btype="bandpass", fs=128.0, output="sos")
        b_n, a_n = iirnotch(50.0, Q=30.0, fs=128.0)
        filt_uv = filtfilt(b_n, a_n, sosfiltfilt(sos, real_128_uv, axis=-1), axis=-1)
        filt_wins = []
        for w in range(60):
            res = preprocess_spikenet2_window(filt_uv[:, w * 128:(w + 1) * 128])
            if res.is_valid and res.tensor_f32 is not None:
                filt_wins.append(res.tensor_f32)
        if filt_wins:
            extra_real["real_wpfa_filtered_diag"] = np.stack(filt_wins, axis=0)

    return batches, extra_real


def main() -> int:
    import onnx
    import onnxruntime as ort
    import torch

    MODEL_OUT_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    model, ckpt_sha, load_mode, state_keys, first_w_shape = _load_upstream_net1d_and_weights()
    print(f"Loaded Net1D ({load_mode}), keys={state_keys}, first_conv={first_w_shape}")

    real_data = _read_wpf_recording_19ch_uv(REAL_RECORDING_DIR)
    real_128_uv = _resample_to_128(*real_data) if real_data is not None else None

    prep_diffs = _run_preprocess_parity(real_128_uv)
    batches, extra_real = _build_inference_batches(real_128_uv)

    # Export ONNX with fixed [batch, 37, 128] and dynamic batch dim.
    dummy = torch.from_numpy(batches["self_test_b1"].copy())
    opset_version = 17
    torch.onnx.export(
        model,
        dummy,
        str(ONNX_OUT_PATH),
        export_params=True,
        opset_version=opset_version,
        do_constant_folding=True,
        input_names=["eeg_37x128"],
        output_names=["ied_score"],
        dynamic_axes={"eeg_37x128": {0: "batch"}, "ied_score": {0: "batch"}},
    )
    onnx_model = onnx.load(str(ONNX_OUT_PATH))
    onnx.checker.check_model(onnx_model)
    onnx_sha = _sha256_file(ONNX_OUT_PATH)
    print(f"ONNX_CHECK_PASS path={ONNX_OUT_PATH} size={ONNX_OUT_PATH.stat().st_size} sha256={onnx_sha}")

    # Equivalence checks: PyTorch CPU vs ONNX Runtime CPU.
    # ORT 1.20.1 has a known Conv+BN/constant-folding drift (~1.15e-4) under ENABLE_BASIC/ALL;
    # ORT_DISABLE_ALL gives ~1e-9 parity. Production backend uses ORT 1.32.0 which gives ~2e-9 even at ENABLE_ALL.
    sess_opts = ort.SessionOptions()
    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    session = ort.InferenceSession(str(ONNX_OUT_PATH), sess_options=sess_opts, providers=["CPUExecutionProvider"])
    eq_report: dict[str, dict[str, object]] = {}
    global_max_diff = 0.0
    baseline_arrays: dict[str, np.ndarray] = {}

    for name, arr in {**batches, **extra_real}.items():
        with torch.no_grad():
            pt_out = model(torch.from_numpy(arr)).cpu().numpy()
        ort_out = session.run(["ied_score"], {"eeg_37x128": arr})[0]
        if pt_out.shape != (arr.shape[0], 1) or ort_out.shape != (arr.shape[0], 1):
            raise RuntimeError(f"Output shape mismatch on {name}: pt={pt_out.shape}, ort={ort_out.shape}")
        if not (np.all(np.isfinite(pt_out)) and np.all(np.isfinite(ort_out))):
            raise RuntimeError(f"Non-finite output on {name}")
        if float(pt_out.min()) < 0.0 or float(pt_out.max()) > 1.0:
            raise RuntimeError(f"Output outside [0, 1] (sigmoid check failed) on {name}")

        max_diff = float(np.max(np.abs(pt_out.astype(np.float64) - ort_out.astype(np.float64))))
        global_max_diff = max(global_max_diff, max_diff)
        pt_hits = np.where(pt_out[:, 0] >= CANDIDATE_THRESHOLD)[0].tolist()
        ort_hits = np.where(ort_out[:, 0] >= CANDIDATE_THRESHOLD)[0].tolist()
        near_thr = np.where(np.abs(pt_out[:, 0] - CANDIDATE_THRESHOLD) <= 1e-3)[0].tolist()
        if pt_hits != ort_hits:
            raise RuntimeError(f"Threshold hits mismatch on {name}: pt={pt_hits}, ort={ort_hits}")
        if max_diff > SPIKENET2_EQUIVALENCE_MAX_ABS_TOL:
            raise RuntimeError(f"Equivalence tolerance exceeded on {name}: {max_diff}")

        eq_report[name] = {
            "batch": int(arr.shape[0]),
            "pt_min": float(pt_out.min()),
            "pt_max": float(pt_out.max()),
            "max_abs_diff": max_diff,
            "hits_at_0_5": pt_hits,
            "near_threshold_indices": near_thr,
        }
        baseline_arrays[f"{name}_input"] = arr
        baseline_arrays[f"{name}_pt_score"] = pt_out.astype(np.float64)
        baseline_arrays[f"{name}_ort_score"] = ort_out.astype(np.float64)

    np.savez_compressed(ARTIFACTS_DIR / "reference_baseline.npz", **baseline_arrays)
    self_test_expected = float(baseline_arrays["self_test_b1_pt_score"][0, 0])

    manifest = {
        "schema_version": SPIKENET2_MODEL_SCHEMA_VERSION,
        "model_id": "spikenet2-bdsp-new-weights",
        "model_version": "1.0.0",
        "contract_version": SPIKENET2_CONTRACT_VERSION,
        "quality_rules_version": SPIKENET2_QUALITY_RULES_VERSION,
        "candidate_rules_version": SPIKENET2_CANDIDATE_RULES_VERSION,
        "source_repo": "https://github.com/bdsp-core/SpikeNet2",
        "source_license": "CC BY-NC 4.0 (Non-Commercial; redistribution prohibited without separate permission)",
        "local_research_approved": False,
        "redistribution_allowed": False,
        "source_ckpt_filename": CKPT_PATH.name,
        "source_ckpt_sha256": ckpt_sha,
        "onnx_filename": ONNX_FILENAME,
        "onnx_sha256": onnx_sha,
        "onnx_opset": opset_version,
        "input_name": "eeg_37x128",
        "output_name": "ied_score",
        "input_shape": ["batch", 37, 128],
        "output_shape": ["batch", 1],
        "sfreq_hz": SPIKENET2_MODEL_SFREQ_HZ,
        "window_samples": SPIKENET2_WINDOW_SAMPLES,
        "default_step_samples": SPIKENET2_TRIAL_STEP_SAMPLES,
        "output_is_sigmoid": True,
        "equivalence_verified": True,
        "equivalence_max_abs_diff": global_max_diff,
        "equivalence_tolerance": SPIKENET2_EQUIVALENCE_MAX_ABS_TOL,
        "self_test_seed": SELF_TEST_SEED,
        "self_test_expected_score": self_test_expected,
        "conversion_environment": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "onnx": onnx.__version__,
            "onnxruntime": ort.__version__,
            "numpy": np.__version__,
            "load_mode": load_mode,
        },
    }
    MANIFEST_OUT_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = {
        "ckpt_sha256": ckpt_sha,
        "onnx_sha256": onnx_sha,
        "onnx_size_bytes": ONNX_OUT_PATH.stat().st_size,
        "load_mode": load_mode,
        "state_dict_keys": state_keys,
        "first_conv_shape": list(first_w_shape),
        "self_test_expected_score": self_test_expected,
        "global_max_abs_diff": global_max_diff,
        "preprocess_parity": prep_diffs,
        "equivalence": eq_report,
    }
    (ARTIFACTS_DIR / "repro_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("EQUIVALENCE_PASS", json.dumps({"global_max_abs_diff": global_max_diff, "self_test_expected_score": self_test_expected}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
