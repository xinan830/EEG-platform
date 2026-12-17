"""Observation-space Gaussian-HMM over gap-isolated multichannel envelopes."""

from contextlib import nullcontext
import math
from typing import Callable, ContextManager

from hmmlearn import __version__ as HMMLEARN_VERSION
from hmmlearn.hmm import GaussianHMM
import numpy as np
from sklearn.metrics import adjusted_rand_score

from .envelope_cap_topomap import TopomapGeometryContext
from .envelope_features import EnvelopeFeatureSet
from .gaussian_hmm_fitting import (
    GaussianHmmUnavailableError, _fit_single_hmm, _validate_converged_hmm,
    hmm_parameter_count,
)
from .gaussian_hmm_states import build_hmm_states, order_hmm_states
from .gaussian_hmm_types import GaussianHmmFitResult, HmmStateResult, HmmTransitionResult

GAUSSIAN_HMM_ALGORITHM_VERSION = "eeg-gaussian-hmm-v2"
GAUSSIAN_HMM_MODEL_FAMILY = "observation_space_gaussian_hmm_not_tde_hmm"


def fit_gaussian_hmm(
    feature_set: EnvelopeFeatureSet,
    *,
    state_count: int = 4,
    standardize_mode: str = "channel_zscore",
    covariance_type: str = "diag",
    n_iter: int = 500,
    tol: float = 1e-4,
    min_covar: float = 1e-3,
    random_seed: int = 42,
    restart_count: int = 5,
    compute_candidate_k: bool = True,
    effective_bin_s: float = 0.1,
    topomap_geometry: TopomapGeometryContext | None = None,
    check_cancelled: Callable[[], None] = lambda: None,
    batch_chunk_lease: Callable[[], ContextManager[object]] = nullcontext,
) -> GaussianHmmFitResult:
    """Fit Gaussian-HMM over contiguous clean runs with identifiability and hard convergence gates."""
    check_cancelled()
    n_bins = len(feature_set.bins)
    avail = [b.available for b in feature_set.bins]
    reasons = [b.unavailable_reason for b in feature_set.bins]
    min_run_bins = max(5, int(state_count))

    kept_runs: list[tuple[int, int]] = []
    for rs, re in feature_set.valid_runs:
        if re - rs < min_run_bins:
            for idx in range(rs, re):
                avail[idx] = False
                reasons[idx] = "RUN_TOO_SHORT_FOR_HMM"
        else:
            kept_runs.append((rs, re))

    if not kept_runs:
        raise GaussianHmmUnavailableError(
            "RUN_TOO_SHORT_FOR_HMM",
            f"无长度不少于 {min_run_bins} 个分箱的连续清洁段，无法拟合 Gaussian-HMM。",
        )

    valid_indices = [idx for rs, re in kept_runs for idx in range(rs, re)]
    lengths = [re - rs for rs, re in kept_runs]
    n_valid = len(valid_indices)
    raw_uv = feature_set.bin_features_uv[valid_indices, :]
    ch_means = np.mean(raw_uv, axis=0)
    ch_stds = np.std(raw_uv, axis=0)
    non_const = ch_stds > 1e-12
    excluded_const = int(np.count_nonzero(~non_const))
    d_fit = int(np.count_nonzero(non_const))
    if d_fit < 2:
        raise GaussianHmmUnavailableError("INSUFFICIENT_FEATURE_VARIANCE", "有效通道中非常量包络特征不足 2 个，无法拟合 HMM。")

    fit_x = raw_uv[:, non_const]
    if standardize_mode == "channel_zscore":
        fit_x = (fit_x - ch_means[non_const]) / ch_stds[non_const]

    n_params = hmm_parameter_count(state_count, d_fit, covariance_type)
    if n_valid < 3 * n_params:
        raise GaussianHmmUnavailableError(
            "INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE",
            f"有效分箱 ({n_valid}) 少于模型参数量 ({n_params}) 的 3 倍（{3 * n_params}），无法稳定估计 {covariance_type} 协方差。",
        )

    def fit(k: int, seed: int):
        with batch_chunk_lease():
            check_cancelled()
            fitted = _fit_single_hmm(
                fit_x, lengths, k=k, covariance_type=covariance_type,
                n_iter=n_iter, tol=tol, min_covar=min_covar, seed=seed,
                check_cancelled=check_cancelled,
            )
            check_cancelled()
        return fitted

    def decode(model: GaussianHMM, *, posterior: bool = False):
        with batch_chunk_lease():
            check_cancelled()
            result = model.predict_proba(fit_x, lengths) if posterior else model.predict(fit_x, lengths)
            check_cancelled()
        return np.asarray(result, dtype=np.float64 if posterior else np.int64)

    seeds = [int(random_seed) + 101 * i for i in range(int(restart_count))]
    converged_fits: list[tuple[int, GaussianHMM, float, np.ndarray]] = []
    for seed in seeds:
        check_cancelled()
        fitted = fit(state_count, seed)
        if fitted is None:
            continue
        model, ll = fitted
        raw_labels = decode(model)
        converged_fits.append((seed, model, ll, raw_labels))

    if not converged_fits:
        raise GaussianHmmUnavailableError(
            "HMM_DID_NOT_CONVERGE",
            f"全部 {len(seeds)} 次随机重启均未在 {n_iter} 次迭代内收敛，拒绝返回未收敛的 HMM 状态序列。",
        )

    best_seed, best_model, best_ll, best_raw_labels = max(converged_fits, key=lambda item: item[2])
    best_post = decode(best_model, posterior=True)

    perm = order_hmm_states(best_model, best_raw_labels, raw_uv, best_post)
    inv_map = {old_cid: new_idx + 1 for new_idx, old_cid in enumerate(perm)}
    primary_labels = np.asarray([inv_map[int(c)] for c in best_raw_labels], dtype=np.int64)
    permuted_post = best_post[:, perm]
    permuted_transmat = np.asarray(best_model.transmat_, dtype=np.float64)[np.ix_(perm, perm)]

    grid_labels: list[int | None] = [None] * n_bins
    grid_post: list[list[float] | None] = [None] * n_bins
    for pos, lbl, prow in zip(valid_indices, primary_labels, permuted_post, strict=True):
        grid_labels[pos] = int(lbl)
        grid_post[pos] = [float(v) for v in prow]

    run_lengths: dict[int, list[int]] = {s: [] for s in range(1, state_count + 1)}
    cur_s: int | None = None
    cur_len = 0
    for lbl in grid_labels:
        if lbl is None:
            if cur_s is not None:
                run_lengths[cur_s].append(cur_len)
                cur_s, cur_len = None, 0
        elif lbl == cur_s:
            cur_len += 1
        else:
            if cur_s is not None:
                run_lengths[cur_s].append(cur_len)
            cur_s, cur_len = lbl, 1
    if cur_s is not None:
        run_lengths[cur_s].append(cur_len)

    valid_dur_s = float(n_valid * effective_bin_s)
    valid_min = valid_dur_s / 60.0 if valid_dur_s > 0.0 else 0.0
    coverage = float(n_valid / n_bins) if n_bins else 0.0
    geom = topomap_geometry or TopomapGeometryContext(False, "未提供电极空间几何。", (), (), (), None, None, None, None, 0.0)

    with batch_chunk_lease():
        check_cancelled()
        states = build_hmm_states(
            best_model, perm, primary_labels, run_lengths, ch_means, ch_stds,
            non_const, standardize_mode, effective_bin_s, valid_min, geom,
        )
        check_cancelled()

    learned_transitions = [
        HmmTransitionResult(sid, f"HMM {sid}", None, [float(v) for v in permuted_transmat[sid - 1]], None)
        for sid in range(1, state_count + 1)
    ]

    emp_counts = np.zeros((state_count, state_count), dtype=np.int64)
    for rs, re in kept_runs:
        for i in range(rs, re - 1):
            a, b = grid_labels[i], grid_labels[i + 1]
            if a is not None and b is not None:
                emp_counts[a - 1, b - 1] += 1
    empirical_transitions = [
        HmmTransitionResult(sid, f"HMM {sid}", 0, None, "NO_OUTGOING_TRANSITIONS")
        if int(np.sum(emp_counts[sid - 1])) == 0 else
        HmmTransitionResult(
            sid, f"HMM {sid}", int(np.sum(emp_counts[sid - 1])),
            [float(v / np.sum(emp_counts[sid - 1])) for v in emp_counts[sid - 1]], None,
        )
        for sid in range(1, state_count + 1)
    ]

    aic = float(-2.0 * best_ll + 2.0 * n_params)
    bic = float(-2.0 * best_ll + n_params * math.log(n_valid))
    ari_values = [float(adjusted_rand_score(primary_labels, lbls)) for seed, _, _, lbls in converged_fits if seed != best_seed]

    cand_diags: list[dict[str, float | int]] = []
    if compute_candidate_k:
        for cand_k in range(2, 7):
            check_cancelled()
            c_params = hmm_parameter_count(cand_k, d_fit, covariance_type)
            if n_valid < 3 * c_params:
                break
            if cand_k == state_count:
                cand_diags.append({"state_count": cand_k, "n_params": c_params, "log_likelihood": best_ll, "aic": aic, "bic": bic})
                continue
            cand_fit = max((trial for seed in seeds if (trial := fit(cand_k, seed)) is not None),
                           key=lambda trial: trial[1], default=None)
            if cand_fit is not None:
                _, c_ll = cand_fit
                cand_diags.append({
                    "state_count": cand_k,
                    "n_params": c_params,
                    "log_likelihood": c_ll,
                    "aic": float(-2.0 * c_ll + 2.0 * c_params),
                    "bic": float(-2.0 * c_ll + c_params * math.log(n_valid)),
                })

    channel_scaling = {
        "standardize_mode": standardize_mode,
        "total_channels": int(raw_uv.shape[1]),
        "excluded_constant_channels": excluded_const,
        "constant_threshold_std": 1e-12,
        "excluded_channel_indices": [int(i) for i in np.flatnonzero(~non_const)],
        "means_uv": [float(v) for v in ch_means],
        "stds_uv": [float(v) for v in ch_stds],
        "z_pattern_basis": "retained_valid_bins",
        "emission_basis": "fitted_gaussian_parameters",
        "excluded_channel_emissions": "unavailable_not_fitted",
    }
    check_cancelled()
    return GaussianHmmFitResult(
        state_labels_per_bin=grid_labels,
        posterior_per_bin=grid_post,
        bin_available=avail,
        bin_reasons=reasons,
        valid_run_count=len(kept_runs),
        states=states,
        learned_transitions=learned_transitions,
        empirical_transitions=empirical_transitions,
        candidate_k_diagnostics=cand_diags,
        log_likelihood=best_ll,
        n_params=n_params,
        aic=aic,
        bic=bic,
        n_iter_used=int(best_model.monitor_.iter),
        converged_restart_count=len(converged_fits),
        best_seed=best_seed,
        stability_seeds=[s for s, _, _, _ in converged_fits if s != best_seed],
        ari_values=ari_values,
        mean_ari=float(np.mean(ari_values)) if ari_values else None,
        min_ari=float(np.min(ari_values)) if ari_values else None,
        excluded_constant_channel_count=excluded_const,
        channel_scaling=channel_scaling,
        valid_duration_s=valid_dur_s,
        coverage_ratio=coverage,
        topomap_available=bool(states[0].topomap["available"]),
        topomap_unavailable_reason=states[0].topomap["unavailable_reason"],
    )
