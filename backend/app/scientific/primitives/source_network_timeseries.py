"""Isolated, default-OFF signed normal-oriented ROI source time-series extractor (G6 research prototype).

NEVER modifies or replaces the production sLORETA display solver (`source_forward_inverse.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Sequence

import mne
import numpy as np

from .source_geometry import STANDARD_19_EEG_CHANNELS
from .source_model_approval import APPROVED_DISPLAY_SURFACE_SHA256

# Strictly default OFF: Phase 6 is a feasibility study, NOT a production feature.
SOURCE_NETWORK_RESEARCH_ENABLED = False
MISSING_SIGNED_SOURCE_TIMESERIES = "MISSING_SIGNED_SOURCE_TIMESERIES"

ROI_NAMES: tuple[str, ...] = (
    "lh_frontal", "lh_parietal", "lh_temporal", "lh_occipital",
    "rh_frontal", "rh_parietal", "rh_temporal", "rh_occipital",
)

# Frozen 64-channel standard 10-10 subset for density comparison (matched against colin27_1005 / standard_1020).
STANDARD_64_EEG_CHANNELS: tuple[str, ...] = (
    "Fp1", "Fpz", "Fp2", "AF7", "AF3", "AFz", "AF4", "AF8",
    "F7", "F5", "F3", "F1", "Fz", "F2", "F4", "F6", "F8",
    "FT7", "FC5", "FC3", "FC1", "FCz", "FC2", "FC4", "FC6", "FT8",
    "T7", "C5", "C3", "C1", "Cz", "C2", "C4", "C6", "T8",
    "TP7", "CP5", "CP3", "CP1", "CPz", "CP2", "CP4", "CP6", "TP8",
    "P7", "P5", "P3", "P1", "Pz", "P2", "P4", "P6", "P8",
    "PO7", "PO3", "POz", "PO4", "PO8",
    "O1", "Oz", "O2", "Iz", "FT9", "FT10",
)


class SourceNetworkInputError(ValueError):
    """Raised when attempting phase connectivity from unsigned summaries or sparse frames."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def validate_source_network_input(payload_kind: str) -> None:
    """Explicitly reject unsigned RMS/Mean or sparse rendering payloads (Task 6.1)."""
    kind = (payload_kind or "").strip().casefold()
    if kind != "signed_normal_timeseries":
        raise SourceNetworkInputError(
            MISSING_SIGNED_SOURCE_TIMESERIES,
            f"输入类型 {payload_kind!r} 不包含有序、有符号、方向定义的源空间时序；"
            "整窗 RMS、Mean、稀疏渲染帧或顶点颜色无法重建相位连接。",
        )


@dataclass(frozen=True)
class SignedRoiTimeSeries:
    roi_data: np.ndarray  # shape (8, n_times), signed float64
    roi_names: tuple[str, ...]
    roi_vertex_counts: tuple[int, ...]
    sfreq_hz: float
    valid_mask: np.ndarray  # shape (n_times,), bool
    orientation_mode: str  # "normal"
    aggregation_mode: str  # "pca_flip"
    channel_count: int
    montage_name: str
    atlas_sha256: str
    empty_rois: tuple[str, ...]


@lru_cache(maxsize=1)
def _load_dk_lobes(expected_sha: str | None = None) -> tuple[np.ndarray, str]:
    import hashlib
    path = Path(__file__).resolve().parents[2] / "assets/topomap_3d/fsaverage_ico5_cortex_v1.npz"
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if expected_sha and sha != expected_sha:
        raise ValueError(f"DK lobe atlas SHA mismatch: {sha} != {expected_sha}")
    with np.load(BytesIO(raw), allow_pickle=False) as z:
        return np.asarray(z["atlas_lobes"], dtype=np.int32), sha


def build_research_forward_and_inverse(
    channel_names: Sequence[str],
    sfreq_hz: float,
    asset_dir: Path | str,
    *,
    montage_name: str = "colin27_1020",
    snr: float = 3.0,
    loose: float = 0.2,
    depth: float = 0.8,
) -> dict[str, object]:
    """Build an isolated research forward+inverse bundle with surface-normal orientation."""
    base = Path(asset_dir).resolve()
    src = mne.read_source_spaces(str(base / "fsaverage-src.fif"), verbose="ERROR")
    bem = mne.read_bem_solution(str(base / "fsaverage-bem-sol.fif"), verbose="ERROR")
    trans = mne.read_trans(str(base / "fsaverage-trans.fif"), verbose="ERROR")

    info = mne.create_info(list(channel_names), float(sfreq_hz), "eeg")
    info.set_montage(montage_name, on_missing="raise")
    fwd = mne.make_forward_solution(
        info, trans=trans, src=src, bem=bem, eeg=True, meg=False, mindist=5.0, n_jobs=1, verbose="ERROR"
    )
    # Build free-orientation surface-oriented forward for depth weighting, plus fixed normal for dipole simulation.
    fwd_surf = mne.convert_forward_solution(
        fwd, surf_ori=True, force_fixed=False, use_cps=True, copy=True, verbose="ERROR"
    )
    fwd_fixed = mne.convert_forward_solution(
        fwd, surf_ori=True, force_fixed=True, use_cps=True, copy=True, verbose="ERROR"
    )
    dummy = mne.EvokedArray(np.zeros((len(channel_names), 2), dtype=np.float64), info, verbose="ERROR")
    dummy.set_eeg_reference("average", projection=True, verbose="ERROR")
    info_proj = dummy.info
    cov = mne.make_ad_hoc_cov(info_proj, verbose="ERROR")
    inv = mne.minimum_norm.make_inverse_operator(
        info_proj, fwd_surf, cov, loose=float(loose), depth=float(depth), verbose="ERROR"
    )
    lambda2 = 1.0 / float(snr * snr)
    inv_prep = mne.minimum_norm.prepare_inverse_operator(inv, 1, lambda2, "sLORETA", copy=True, verbose="ERROR")

    labels, atlas_sha = _load_dk_lobes(APPROVED_DISPLAY_SURFACE_SHA256)
    lh_n = int(src[0]["nuse"])
    rh_n = int(src[1]["nuse"])
    if labels.shape != (lh_n + rh_n,) or any(
        not np.array_equal(space["vertno"], np.arange(space["nuse"])) or
        not np.array_equal(space["vertno"], actual["vertno"])
        for space, actual in zip(src, fwd_fixed["src"], strict=True)
    ):
        raise ValueError("ROI atlas and forward vertices do not match")
    roi_indices: list[np.ndarray] = []
    for hemi_idx, offset in ((0, 0), (1, lh_n)):
        n_hemi = lh_n if hemi_idx == 0 else rh_n
        hemi_labels = labels[offset:offset + n_hemi]
        for group in range(1, 5):
            roi_indices.append(offset + np.nonzero(hemi_labels == group)[0])

    # Extract fixed-orientation gain matrix G (n_ch, n_src) for controlled simulations.
    gain_fixed = np.asarray(fwd_fixed["sol"]["data"], dtype=np.float64)
    return {
        "info_proj": info_proj,
        "fwd_fixed": fwd_fixed,
        "gain_fixed": gain_fixed,
        "inv_prep": inv_prep,
        "lambda2": lambda2,
        "roi_indices": roi_indices,
        "atlas_sha256": atlas_sha,
        "channel_names": tuple(channel_names),
        "montage_name": montage_name,
        "sfreq_hz": float(sfreq_hz),
    }


def _aggregate_pca_flip(vertex_ts: np.ndarray) -> np.ndarray:
    """Deterministic sign-aligned first-mode projection (preserves polarity & phase order)."""
    if vertex_ts.shape[0] == 0:
        return np.zeros((vertex_ts.shape[1],), dtype=np.float64)
    if vertex_ts.shape[0] == 1:
        return vertex_ts[0].copy()
    mean_ts = np.mean(vertex_ts, axis=0)
    xc = vertex_ts - np.mean(vertex_ts, axis=1, keepdims=True)
    # Use thin SVD on centered data; flip sign to align with spatial mean sign.
    _, _, vt = np.linalg.svd(xc, full_matrices=False)
    pc1 = vt[0].copy()
    if float(np.dot(pc1, mean_ts)) < 0.0:
        pc1 = -pc1
    scale = float(np.std(mean_ts))
    pc_std = float(np.std(pc1))
    if pc_std > 1e-30 and scale > 0.0:
        pc1 *= scale / pc_std
    return pc1


def extract_signed_normal_roi_timeseries(
    data_v: np.ndarray,
    valid_mask: np.ndarray,
    bundle: dict[str, object],
    *,
    payload_kind: str = "signed_normal_timeseries",
) -> SignedRoiTimeSeries:
    """Compute signed normal-oriented sLORETA ROI time series while preserving bad-sample mask."""
    validate_source_network_input(payload_kind)
    x = np.asarray(data_v, dtype=np.float64)
    if x.ndim != 2 or x.shape[0] != len(bundle["channel_names"]):
        raise ValueError(f"Expected (n_ch={len(bundle['channel_names'])}, n_times), got {x.shape}")
    mask = np.asarray(valid_mask, dtype=bool)
    if mask.shape != (x.shape[1],):
        raise ValueError("valid_mask shape must match n_times.")

    mask = mask & np.isfinite(x).all(axis=0)
    # Fill masked samples with 0 solely for matrix multiply, then mask output back strictly to NaN.
    x_safe = np.where(mask[None, :], np.where(np.isfinite(x), x, 0.0), 0.0)
    raw = mne.io.RawArray(x_safe, bundle["info_proj"], verbose="ERROR")
    raw.apply_proj(verbose="ERROR")
    stc = mne.minimum_norm.apply_inverse_raw(
        raw, bundle["inv_prep"], lambda2=float(bundle["lambda2"]), method="sLORETA",
        pick_ori="normal", prepared=True, verbose="ERROR",
    )
    src_data = np.asarray(stc.data, dtype=np.float64)

    roi_indices: list[np.ndarray] = bundle["roi_indices"]  # type: ignore[assignment]
    roi_mat = np.full((len(ROI_NAMES), x.shape[1]), np.nan, dtype=np.float64)
    counts: list[int] = []
    empty_rois: list[str] = []
    valid_cols = np.nonzero(mask)[0]

    for i, idx in enumerate(roi_indices):
        counts.append(int(idx.size))
        if idx.size == 0 or valid_cols.size == 0:
            if idx.size == 0:
                empty_rois.append(ROI_NAMES[i])
            continue
        roi_mat[i, valid_cols] = _aggregate_pca_flip(src_data[idx][:, valid_cols])

    return SignedRoiTimeSeries(
        roi_data=roi_mat,
        roi_names=ROI_NAMES,
        roi_vertex_counts=tuple(counts),
        sfreq_hz=float(bundle["sfreq_hz"]),
        valid_mask=mask,
        orientation_mode="normal",
        aggregation_mode="pca_flip",
        channel_count=len(bundle["channel_names"]),
        montage_name=str(bundle["montage_name"]),
        atlas_sha256=str(bundle["atlas_sha256"]),
        empty_rois=tuple(empty_rois),
    )


def default_19ch_names() -> tuple[str, ...]:
    return STANDARD_19_EEG_CHANNELS
