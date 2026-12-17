"""Typed request, response, diagnostics, and provenance contracts for EEG Gaussian-HMM."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.models.analysis_config import OfflinePreprocessingRequest
from app.models.envelope_cap import EnvelopeCapTopomapDto


class GaussianHmmAnalyzeRequest(BaseModel):
    start_s: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    end_s: Optional[float] = Field(default=None, gt=0.0, allow_inf_nan=False)
    band: Literal["delta", "theta", "alpha", "beta", "gamma"] = "alpha"
    envelope_bin_ms: float = Field(default=100.0, ge=20.0, le=1000.0, allow_inf_nan=False)
    standardize_mode: Literal["channel_zscore", "raw_uv"] = "channel_zscore"
    state_count: int = Field(default=4, ge=2, le=8)
    covariance_type: Literal["diag", "spherical", "full"] = "diag"
    n_iter: int = Field(default=500, ge=50, le=500)
    tol: float = Field(default=1e-4, gt=0.0, le=0.1, allow_inf_nan=False)
    min_covar: float = Field(default=1e-3, gt=0.0, le=1.0, allow_inf_nan=False)
    random_seed: int = Field(default=42, ge=0, le=2_147_483_647)
    restart_count: int = Field(default=5, ge=1, le=10)
    compute_candidate_k: bool = True
    montage_id: Optional[str] = None
    preprocessing: OfflinePreprocessingRequest = Field(default_factory=OfflinePreprocessingRequest)
    low_hz: float = Field(default=1.0, gt=0.0, allow_inf_nan=False)
    high_hz: float = Field(default=50.0, gt=0.0, allow_inf_nan=False)
    notch_hz: Optional[float] = Field(default=50.0, gt=0.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _validate_bounds(self) -> "GaussianHmmAnalyzeRequest":
        for name, val in (
            ("start_s", self.start_s),
            ("end_s", self.end_s),
            ("envelope_bin_ms", self.envelope_bin_ms),
            ("tol", self.tol),
            ("min_covar", self.min_covar),
            ("low_hz", self.low_hz),
            ("high_hz", self.high_hz),
            ("notch_hz", self.notch_hz),
        ):
            if val is not None and not math.isfinite(val):
                raise ValueError(f"{name} 必须为有限数值。")
        if self.end_s is not None and self.end_s <= self.start_s:
            raise ValueError("end_s 必须大于 start_s。")
        if self.high_hz <= self.low_hz:
            raise ValueError("high_hz 必须大于 low_hz。")
        return self


class GaussianHmmBinRowDto(BaseModel):
    grid_index: int
    start_sample: int
    end_sample: int
    start_s: float
    end_s: float
    center_s: float
    available: bool
    unavailable_reason: str | None = None
    state_id: int | None = None
    state_label: str | None = None
    posterior_prob: float | None = None


class GaussianHmmStateSummaryDto(BaseModel):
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
    topomap: EnvelopeCapTopomapDto


class GaussianHmmTransitionRowDto(BaseModel):
    from_state_id: int
    from_state_label: str
    outgoing_count: int | None = None
    probabilities: list[float] | None = None
    unavailable_reason: str | None = None


class GaussianHmmCandidateKDto(BaseModel):
    state_count: int
    n_params: int
    log_likelihood: float
    aic: float
    bic: float


class GaussianHmmConvergenceDto(BaseModel):
    converged: bool
    n_iter_used: int
    log_likelihood: float
    n_params: int
    aic: float
    bic: float
    converged_restart_count: int
    restart_count: int
    best_seed: int


class GaussianHmmStabilityDto(BaseModel):
    repeat_count: int
    converged_count: int
    seeds: list[int]
    ari_values: list[float]
    mean_ari: float | None
    min_ari: float | None


class GaussianHmmAnalyzeResponse(BaseModel):
    recording_id: str
    algorithm_version: str
    model_family: str
    implementation_version: str
    hmmlearn_version: str
    band: str
    band_label: str
    band_range_hz: list[float]
    envelope_unit: str = "µV"
    sfreq_hz: float
    requested_start_s: float
    requested_end_s: float
    actual_start_s: float
    actual_end_s: float
    envelope_bin_ms: float
    effective_bin_s: float
    bin_samples: int
    edge_trim_samples: int
    edge_trim_s: float
    standardize_mode: str
    covariance_type: str
    state_count: int
    excluded_constant_channel_count: int
    random_seed: int
    restart_count: int
    channels: list[str]
    excluded_non_cortical_channels: list[str]
    total_bin_count: int
    valid_bin_count: int
    unavailable_bin_count: int
    valid_run_count: int
    valid_duration_s: float
    coverage_ratio: float
    topomap_available: bool
    topomap_unavailable_reason: str | None = None
    convergence: GaussianHmmConvergenceDto
    states: list[GaussianHmmStateSummaryDto]
    bins: list[GaussianHmmBinRowDto]
    learned_transition_matrix: list[GaussianHmmTransitionRowDto]
    empirical_transition_matrix: list[GaussianHmmTransitionRowDto]
    candidate_k_diagnostics: list[GaussianHmmCandidateKDto]
    stability: GaussianHmmStabilityDto
    warnings: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)
