"""Pinned hmmlearn fitting adapter, numerical convergence gate and covariance units."""

from concurrent.futures import CancelledError
import math
from typing import Callable

from hmmlearn.base import ConvergenceMonitor
from hmmlearn.hmm import GaussianHMM
import numpy as np


class GaussianHmmUnavailableError(ValueError):
    """A model cannot satisfy the declared scientific acceptance conditions."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def hmm_parameter_count(k: int, d: int, covariance_type: str) -> int:
    """Free initial/transition, mean and covariance parameters, without priors."""
    covariance_counts = {"diag": k * d, "spherical": k, "full": k * d * (d + 1) // 2}
    if covariance_type not in covariance_counts:
        raise ValueError(f"不支持的协方差类型: {covariance_type}")
    return (k - 1) + k * (k - 1) + k * d + covariance_counts[covariance_type]


def emission_covariances(model: GaussianHMM) -> np.ndarray:
    """Expand fitted covariance to (states, features, features) in fit-scale units.

    hmmlearn 0.3.3 stores spherical variances repeated per feature in _covars_;
    its public expansion flattens those repeats into extra apparent states.
    Read the pinned solver representation explicitly for all supported modes.
    """
    k, d = model.means_.shape
    cov = np.asarray(model._covars_, dtype=np.float64)
    if model.covariance_type == "full":
        return cov.reshape(k, d, d)
    if model.covariance_type == "diag":
        return np.asarray([np.diag(row) for row in cov.reshape(k, d)])
    if model.covariance_type == "spherical":
        variances = cov.reshape(k, -1)
        if not np.allclose(variances, variances[:, :1], atol=0.0, rtol=1e-12):
            raise ValueError("球形协方差包含不一致的通道方差。")
        return variances[:, 0, None, None] * np.eye(d)[None, :, :]
    raise ValueError("不支持的 HMM 协方差类型。")


def _roundoff_limit(values: np.ndarray) -> float:
    return max(1e-8, 64 * np.finfo(np.float64).eps * max(1.0, float(np.max(np.abs(values)))))


def _validate_converged_hmm(model: GaussianHMM, x: np.ndarray, lengths: list[int]) -> float | None:
    """Accept a finite likelihood plateau, never iteration-budget exhaustion alone."""
    history = np.asarray(model.monitor_.history, dtype=np.float64)
    if history.size < 2 or not np.all(np.isfinite(history)):
        return None
    deltas = np.diff(history)
    roundoff = _roundoff_limit(history)
    if np.any(deltas < -roundoff) or not (-roundoff <= deltas[-1] < model.tol):
        return None
    try:
        ll = float(model.score(x, lengths))
        covariance = emission_covariances(model)
        start = np.asarray(model.startprob_)
        transitions = np.asarray(model.transmat_)
        if not all(np.all(np.isfinite(v)) for v in (start, transitions, model.means_, covariance)):
            return None
        if np.any(start < 0.0) or np.any(transitions < 0.0):
            return None
        if not np.isclose(np.sum(start), 1.0, atol=1e-8, rtol=0.0):
            return None
        if not np.allclose(np.sum(transitions, axis=1), 1.0, atol=1e-8, rtol=0.0):
            return None
        if not np.allclose(covariance, covariance.swapaxes(1, 2), atol=1e-12, rtol=1e-10):
            return None
        if np.any(np.linalg.eigvalsh(covariance) <= 0.0):
            return None
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        return None
    # score() evaluates the last M-step, while monitor history precedes that step.
    if not math.isfinite(ll) or ll < history[-1] - _roundoff_limit(np.append(history[-1], ll)):
        return None
    return ll


class _CancellableMonitor(ConvergenceMonitor):
    def __init__(self, tol: float, n_iter: int, check_cancelled: Callable[[], None]) -> None:
        super().__init__(tol, n_iter, False)
        self._check_cancelled = check_cancelled

    def report(self, log_prob: float) -> None:
        self._check_cancelled()
        if not math.isfinite(log_prob):
            raise FloatingPointError("Non-finite HMM likelihood")
        super().report(log_prob)


def _fit_single_hmm(
    x: np.ndarray, lengths: list[int], *, k: int, covariance_type: str,
    n_iter: int, tol: float, min_covar: float, seed: int,
    check_cancelled: Callable[[], None] = lambda: None,
) -> tuple[GaussianHMM, float] | None:
    check_cancelled()
    model = GaussianHMM(n_components=k, covariance_type=covariance_type, n_iter=n_iter,
                        tol=tol, min_covar=min_covar, random_state=seed)
    model.monitor_ = _CancellableMonitor(tol, n_iter, check_cancelled)
    try:
        # An empty state can produce 0/0 in the M-step. Abandon only this
        # restart immediately instead of running EM for hundreds of NaN steps.
        with np.errstate(invalid="raise"):
            model.fit(x, lengths)
        check_cancelled()
        ll = _validate_converged_hmm(model, x, lengths)
        check_cancelled()
    except CancelledError:
        raise
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        check_cancelled()
        return None
    return None if ll is None else (model, ll)
