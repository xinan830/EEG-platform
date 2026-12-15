"""Model-parameter emission projection and deterministic HMM state presentation."""

from dataclasses import replace

from hmmlearn.hmm import GaussianHMM
import numpy as np

from .envelope_cap_topomap import TopomapGeometryContext, render_envelope_state_topomap
from .gaussian_hmm_fitting import GaussianHmmUnavailableError, emission_covariances
from .gaussian_hmm_types import HmmStateResult


def order_hmm_states(model: GaussianHMM, labels: np.ndarray, raw_uv: np.ndarray,
                     posterior: np.ndarray) -> list[int]:
    """Order content, not latent IDs; refuse indistinguishable canonical identities."""
    covariances = emission_covariances(model)
    keys = []
    for cid in range(model.n_components):
        members = np.flatnonzero(labels == cid)
        empirical = np.mean(raw_uv[members], axis=0) if members.size else np.full(raw_uv.shape[1], np.inf)
        key = (-int(members.size), float(np.mean(empirical)), tuple(empirical),
               int(members[0]) if members.size else len(labels),
               tuple(model.means_[cid]), tuple(covariances[cid].ravel()),
               float(model.startprob_[cid]), tuple(posterior[:, cid]))
        keys.append(key)
    if len(set(keys)) != len(keys):
        raise GaussianHmmUnavailableError("AMBIGUOUS_HMM_STATE_LABELS", "存在无法唯一编号的等价隐状态，请减少状态数。")
    return sorted(range(model.n_components), key=keys.__getitem__)


def build_hmm_states(
    model: GaussianHMM, perm: list[int], labels: np.ndarray,
    run_lengths: dict[int, list[int]], means_uv: np.ndarray, stds_uv: np.ndarray,
    non_const: np.ndarray, standardize_mode: str, effective_bin_s: float,
    valid_min: float, geometry: TopomapGeometryContext,
) -> list[HmmStateResult]:
    """Inverse-transform fitted means and marginal variances to µV and µV².

    Excluded constant channels have no estimated emissions: return null, including
    in exports. A state absent from Viterbi still has its actual fitted emission.
    """
    covariance = emission_covariances(model)
    d = len(means_uv)
    states = []
    for sid, cid in enumerate(perm, 1):
        mean = np.asarray(model.means_[cid])
        variance = np.diag(covariance[cid])
        if standardize_mode == "channel_zscore":
            mean = mean * stds_uv[non_const] + means_uv[non_const]
            variance = variance * stds_uv[non_const] ** 2
        pattern_uv = np.full(d, np.nan)
        pattern_z = np.full(d, np.nan)
        variance_uv2 = np.full(d, np.nan)
        pattern_uv[non_const] = mean
        pattern_z[non_const] = (mean - means_uv[non_const]) / stds_uv[non_const]
        variance_uv2[non_const] = variance
        state_geometry = geometry
        if geometry.available and any(not non_const[i] for i in geometry.channel_indices):
            state_geometry = replace(geometry, available=False,
                unavailable_reason="地形图包含未参与发射估计的常量通道，已禁用插值。")
        topomap = render_envelope_state_topomap(state_geometry, pattern_uv)
        runs = run_lengths[sid]
        bin_count = int(np.count_nonzero(labels == sid))
        states.append(HmmStateResult(
            state_id=sid, state_label=f"HMM {sid}", bin_count=bin_count,
            occupancy=float(bin_count / len(labels)), run_count=len(runs),
            occurrence_per_valid_min=float(len(runs) / valid_min),
            mean_duration_s=float(np.mean(runs) * effective_bin_s) if runs else 0.0,
            mean_envelope_uv=float(np.mean(mean)), max_envelope_uv=float(np.max(mean)),
            emission_mean_uv=[float(v) if non_const[i] else None for i, v in enumerate(pattern_uv)],
            emission_mean_z=[float(v) if non_const[i] else None for i, v in enumerate(pattern_z)],
            emission_var_uv2=[float(v) if non_const[i] else None for i, v in enumerate(variance_uv2)],
            topomap=topomap,
        ))
    return states
