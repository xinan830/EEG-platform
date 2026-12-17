"""Scientific result structures for observation-space Gaussian-HMM."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class HmmStateResult:
    state_id: int
    state_label: str
    bin_count: int
    occupancy: float
    run_count: int
    occurrence_per_valid_min: float
    mean_duration_s: float
    mean_envelope_uv: float
    max_envelope_uv: float
    emission_mean_uv: list[float | None]
    emission_mean_z: list[float | None]
    emission_var_uv2: list[float | None]
    topomap: dict[str, Any]


@dataclass(frozen=True)
class HmmTransitionResult:
    from_state_id: int
    from_state_label: str
    outgoing_count: int | None
    probabilities: list[float] | None
    unavailable_reason: str | None


@dataclass(frozen=True)
class GaussianHmmFitResult:
    state_labels_per_bin: list[int | None]
    posterior_per_bin: list[list[float] | None]
    bin_available: list[bool]
    bin_reasons: list[str | None]
    valid_run_count: int
    states: list[HmmStateResult]
    learned_transitions: list[HmmTransitionResult]
    empirical_transitions: list[HmmTransitionResult]
    candidate_k_diagnostics: list[dict[str, float | int]]
    log_likelihood: float
    n_params: int
    aic: float
    bic: float
    n_iter_used: int
    converged_restart_count: int
    best_seed: int
    stability_seeds: list[int]
    ari_values: list[float]
    mean_ari: float | None
    min_ari: float | None
    excluded_constant_channel_count: int
    channel_scaling: dict[str, Any]
    valid_duration_s: float
    coverage_ratio: float
    topomap_available: bool
    topomap_unavailable_reason: str | None


