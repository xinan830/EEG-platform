"""Frozen Phase 6 research protocol: coarse ROI alpha debiased wPLI^2 + symmetric orthogonalization."""

from __future__ import annotations

from typing import Literal

import numpy as np
from scipy.signal import butter, sosfiltfilt, hilbert

PROTOCOL_VERSION = "source-net-feasibility-v2"
TARGET_BAND = ("alpha", 8.0, 13.0)
CONNECTIVITY_METRIC = "debiased_wpli_squared"
LEAKAGE_METHODS = ("none", "symmetric_orthogonalization")
SURROGATE_METHOD = "circular_time_shift"

# Pre-registered usability pass thresholds (locked BEFORE viewing validation seeds 200..219).
PRE_REGISTERED_THRESHOLDS = {
    "uncoupled_noise_fpr_max": 0.05,
    "single_source_spread_fpr_max": 0.10,
    "zero_lag_fpr_max": 0.10,
    "target_edge_detection_min_snr3db": 0.70,
    "off_target_leakage_max_snr3db": 0.15,
    "lr_swap_detection_min_snr3db": 0.70,
}


def bandpass_alpha(roi_data: np.ndarray, sfreq_hz: float, *, low_hz: float = 8.0, high_hz: float = 13.0) -> np.ndarray:
    """Zero-phase Butterworth bandpass on finite ROI time series (n_rois, n_times)."""
    if roi_data.ndim != 2 or roi_data.shape[0] < 2 or not np.all(np.isfinite(roi_data)):
        raise ValueError("Expected at least two continuous finite ROI time series; split gaps before filtering")
    sos = butter(4, [low_hz, high_hz], btype="bandpass", fs=sfreq_hz, output="sos")
    return sosfiltfilt(sos, roi_data, axis=-1)


def symmetric_orthogonalization(x: np.ndarray) -> np.ndarray:
    """Row-normalized symmetric polar orthogonalization on (n_rois, n_times)."""
    # Remove per-ROI mean and work with rows = ROIs
    xc = x - np.mean(x, axis=1, keepdims=True)
    # Economy SVD of Z^T = U S V^T -> nearest orthogonal rows P = V U^T (scaled to match original norms)
    norms = np.linalg.norm(xc, axis=1, keepdims=True)
    norms_safe = np.where(norms > 1e-30, norms, 1.0)
    z = xc / norms_safe
    u, s, vt = np.linalg.svd(z.T, full_matrices=False)
    if s.size != len(xc) or s[-1] <= np.finfo(float).eps * max(z.shape) * s[0]:
        raise ValueError("Rank-deficient ROI signals")
    p = (u @ vt).T
    return p * norms_safe


def debiased_wpli_squared_matrix(analytic: np.ndarray, *, epoch_samples: int) -> np.ndarray:
    """Compute Vinck et al. (2011) debiased squared wPLI across epochs of analytic signal (n_rois, n_times)."""
    return _epoch_scores(analytic, epoch_samples)


def _epoch_scores(x, size):
    n = x.shape[-1] // size
    if n < 4:
        raise ValueError("At least four complete epochs required")
    z = x[..., :n * size].reshape(*x.shape[:-1], n, size).swapaxes(-3, -2)
    # Im(z_i * conj(z_j)); the common epoch scale cancels from the ratio.
    cross = z.imag.copy() @ z.real.swapaxes(-1, -2).copy()
    im = cross - cross.swapaxes(-1, -2)
    squares = (im * im).sum(axis=-3)
    denom = np.abs(im).sum(axis=-3)**2 - squares
    numerator = im.sum(axis=-3)**2 - squares
    offdiag = ~np.eye(x.shape[-2], dtype=bool)
    if not np.all(np.isfinite(denom[..., offdiag]) & (denom[..., offdiag] > 0)):
        raise ValueError("Undefined debiased wPLI denominator")
    return np.divide(numerator, denom, out=np.zeros_like(denom), where=offdiag)


def compute_roi_wpli(
    roi_data: np.ndarray,
    sfreq_hz: float,
    *,
    leakage: Literal["none", "symmetric_orthogonalization"] = "none",
    epoch_s: float = 2.0,
) -> np.ndarray:
    """Bandpass -> optional symmetric orthogonalization -> Hilbert -> debiased wPLI^2."""
    if leakage not in LEAKAGE_METHODS or not np.isfinite(epoch_s) or epoch_s <= 0:
        raise ValueError("Invalid leakage or epoch specification")
    band = bandpass_alpha(roi_data, sfreq_hz)
    if leakage == "symmetric_orthogonalization":
        band = symmetric_orthogonalization(band)
    analytic = hilbert(band, axis=1)
    epoch_samples = max(8, int(round(epoch_s * sfreq_hz)))
    return debiased_wpli_squared_matrix(analytic, epoch_samples=epoch_samples)


def bh_fdr_edges(p_matrix: np.ndarray, *, alpha: float = 0.05) -> np.ndarray:
    """Benjamini-Hochberg FDR over the upper-triangle undirected edges."""
    n = p_matrix.shape[0]
    iu = np.triu_indices(n, k=1)
    pvals = p_matrix[iu]
    m = len(pvals)
    order = np.argsort(pvals)
    ranked = pvals[order]
    thresholds = (np.arange(1, m + 1) / float(m)) * alpha
    passed = np.nonzero(ranked <= thresholds)[0]
    sig = np.zeros(m, dtype=bool)
    if passed.size > 0:
        sig[order[:int(passed[-1]) + 1]] = True
    out = np.zeros((n, n), dtype=bool)
    out[iu] = sig
    out = out | out.T
    return out


def circular_shift_fdr_test(
    roi_data: np.ndarray,
    sfreq_hz: float,
    *,
    leakage: Literal["none", "symmetric_orthogonalization"] = "none",
    n_surrogates: int = 1000,
    seed: int = 0,
    alpha: float = 0.05,
    epoch_s: float = 2.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (observed_wpli, p_matrix, sig_mask) using time-preserving circular shifts + BH-FDR."""
    edges = len(roi_data) * (len(roi_data) - 1) // 2
    if not 0 < alpha < 1 or n_surrogates < 1000 or 1 / (n_surrogates + 1) > alpha / max(edges, 1):
        raise ValueError("Insufficient surrogate resolution for the first BH rank")
    rng = np.random.default_rng(seed)
    if leakage not in LEAKAGE_METHODS or not np.isfinite(epoch_s) or epoch_s <= 0:
        raise ValueError("Invalid leakage or epoch specification")
    band = bandpass_alpha(roi_data, sfreq_hz)
    if leakage == "symmetric_orthogonalization":
        band = symmetric_orthogonalization(band)
    analytic = hilbert(band, axis=1)
    ep_n = max(8, int(round(epoch_s * sfreq_hz)))
    obs = debiased_wpli_squared_matrix(analytic, epoch_samples=ep_n)

    n_roi, n_t = analytic.shape
    min_shift = max(ep_n, n_t // 10)
    max_shift = max(min_shift + 1, n_t - min_shift)
    exceed = np.zeros((n_roi, n_roi), dtype=np.int32)
    for start in range(0, n_surrogates, 32):
        count = min(32, n_surrogates - start)
        shifts = rng.integers(min_shift, max_shift, size=(count, n_roi, 1))
        idx = (np.arange(n_t) - shifts) % n_t
        values = analytic[np.arange(n_roi)[:, None], idx]
        exceed += np.count_nonzero(_epoch_scores(values, ep_n) >= obs, axis=0)

    p_mat = (exceed + 1.0) / float(n_surrogates + 1)
    np.fill_diagonal(p_mat, 1.0)
    sig = bh_fdr_edges(p_mat, alpha=alpha)
    return obs, p_mat, sig
