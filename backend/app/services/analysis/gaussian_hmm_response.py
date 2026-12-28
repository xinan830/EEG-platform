"""Response DTO builder for observation-space multi-channel EEG Gaussian-HMM."""

from __future__ import annotations

from typing import Any

from app.scientific.contracts.execution_snapshot import SnapshotParamItem
from app.services.analysis.execution_snapshot_builder import build_execution_snapshot
from app.services.analysis.execution_snapshot_extractors import extract_signal_processing
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.models.envelope_cap import EnvelopeCapTopomapDto, EnvelopeCapTopomapPointDto
from app.models.gaussian_hmm import (
    GaussianHmmAnalyzeRequest,
    GaussianHmmAnalyzeResponse,
    GaussianHmmBinRowDto,
    GaussianHmmCandidateKDto,
    GaussianHmmConvergenceDto,
    GaussianHmmStabilityDto,
    GaussianHmmStateSummaryDto,
    GaussianHmmTransitionRowDto,
)
from app.scientific.primitives import (
    BAND_LABELS,
    BAND_RANGES_HZ,
    GAUSSIAN_HMM_ALGORITHM_VERSION,
    GAUSSIAN_HMM_MODEL_FAMILY,
    HMMLEARN_VERSION,
)


def build_gaussian_hmm_response(
    *,
    recording_id: str,
    request_id: str | None,
    implementation_version: str,
    source_identity: str,
    source_sha256: str | None = None,
    montage_name: str,
    effective_ref: str,
    electrode_geometry: dict[str, Any] | None,
    sfreq: float,
    total_samples: int,
    cortical_channels: list[str],
    excluded_non_cortical: list[str],
    request: GaussianHmmAnalyzeRequest,
    grid: Any,
    feature_set: Any,
    fit_result: Any,
    warnings: list[str],
) -> GaussianHmmAnalyzeResponse:
    low_hz, high_hz = BAND_RANGES_HZ[request.band]
    bin_dtos = []
    for idx, b in enumerate(feature_set.bins):
        lbl = fit_result.state_labels_per_bin[idx]
        post_row = fit_result.posterior_per_bin[idx]
        post_prob = float(post_row[lbl - 1]) if (lbl is not None and post_row is not None) else None
        bin_dtos.append(GaussianHmmBinRowDto(
            grid_index=b.grid_index,
            start_sample=b.start_sample,
            end_sample=b.end_sample,
            start_s=float(b.start_s),
            end_s=float(b.end_s),
            center_s=float(b.center_s),
            available=bool(fit_result.bin_available[idx]),
            unavailable_reason=fit_result.bin_reasons[idx],
            state_id=lbl,
            state_label=f"HMM {lbl}" if lbl is not None else None,
            posterior_prob=post_prob,
        ))
    valid_cnt = sum(1 for ok in fit_result.bin_available if ok)
    states_dto = [
        GaussianHmmStateSummaryDto(
            state_id=s.state_id,
            state_label=s.state_label,
            bin_count=s.bin_count,
            occupancy=float(s.occupancy),
            run_count=s.run_count,
            occurrence_per_valid_min=float(s.occurrence_per_valid_min),
            mean_duration_s=float(s.mean_duration_s),
            mean_envelope_uv=float(s.mean_envelope_uv),
            max_envelope_uv=float(s.max_envelope_uv),
            emission_mean_uv=s.emission_mean_uv,
            emission_mean_z=s.emission_mean_z,
            emission_var_uv2=s.emission_var_uv2,
            topomap=EnvelopeCapTopomapDto(
                available=bool(s.topomap["available"]),
                unavailable_reason=s.topomap["unavailable_reason"],
                spatial_coverage_ratio=float(s.topomap["spatial_coverage_ratio"]),
                min_value=float(s.topomap["min_value"]),
                max_value=float(s.topomap["max_value"]),
                mean_value=float(s.topomap["mean_value"]),
                points=[EnvelopeCapTopomapPointDto(**pt) for pt in s.topomap["points"]],
                grid_width=int(s.topomap["grid_width"]),
                grid_height=int(s.topomap["grid_height"]),
                grid_values=s.topomap["grid_values"],
            ),
        )
        for s in fit_result.states
    ]
    effective_ev = build_effective_evidence_v1(
        analysis_request=request,
        recording_id=recording_id,
        source_sha256=source_sha256 or source_identity,
        algorithm_id="gaussian_hmm",
        algorithm_version=GAUSSIAN_HMM_ALGORITHM_VERSION,
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s) if request.end_s is not None else None,
        effective_start_s=float(grid.start_sample / sfreq),
        effective_end_s=float(feature_set.bins[-1].end_sample / sfreq),
        original_sfreq_hz=float(sfreq),
        effective_sfreq_hz=float(sfreq),
        effective_channels=cortical_channels,
        excluded_channels=excluded_non_cortical,
        selected_reference=str(effective_ref),
        effective_reference=str(effective_ref),
        preprocessing_identity=str(source_identity),
        band_id=str(request.band),
        low_hz=float(low_hz),
        high_hz=float(high_hz),
        unit="posterior_prob",
        quality_status="valid" if valid_cnt > 0 else "invalid",
        sample_start=int(grid.start_sample),
        sample_end=int(feature_set.bins[-1].end_sample),
        effective_clean_duration_s=float(fit_result.valid_duration_s),
        request_id=request_id,
    )
    execution_snapshot = build_execution_snapshot(
        effective_evidence=effective_ev,
        algorithm_label="Gaussian-HMM",
        signal_processing=extract_signal_processing(
            preprocessing=request.preprocessing.model_dump(mode="json") if request.preprocessing else None,
            filter_low_hz=float(request.low_hz),
            filter_high_hz=float(request.high_hz),
            notch_hz=None if request.notch_hz is None else float(request.notch_hz),
            filter_phase="zero_phase",
            preprocessing_identity=str(source_identity),
        ),
        algorithm_params=[
            SnapshotParamItem("band", "目标频段", f"{BAND_LABELS[request.band]} ({low_hz:g}–{high_hz:g} Hz)"),
            SnapshotParamItem("bin_ms", "时间分箱", f"{float(request.envelope_bin_ms):g} ms"),
            SnapshotParamItem("state_count", "状态数 K", str(request.state_count)),
            SnapshotParamItem("covariance", "协方差类型", str(request.covariance_type)),
            SnapshotParamItem("convergence", "收敛状态", f"已收敛 ({fit_result.n_iter_used} 轮)"),
        ],
        input_unit="posterior_prob",
        scope_kind="interval",
        explicit_coverage_ratio=float(fit_result.coverage_ratio),
        selected_montage_id=request.montage_id,
        warnings=warnings,
    )
    return GaussianHmmAnalyzeResponse(
        recording_id=recording_id,
        algorithm_version=GAUSSIAN_HMM_ALGORITHM_VERSION,
        model_family=GAUSSIAN_HMM_MODEL_FAMILY,
        implementation_version=implementation_version,
        hmmlearn_version=str(HMMLEARN_VERSION),
        band=request.band,
        band_label=BAND_LABELS[request.band],
        band_range_hz=[low_hz, high_hz],
        sfreq_hz=float(sfreq),
        requested_start_s=float(request.start_s),
        requested_end_s=float(request.end_s) if request.end_s is not None else float(total_samples / sfreq),
        actual_start_s=float(grid.start_sample / sfreq),
        actual_end_s=float(feature_set.bins[-1].end_sample / sfreq),
        envelope_bin_ms=float(request.envelope_bin_ms),
        effective_bin_s=float(grid.effective_bin_s),
        bin_samples=grid.bin_samples,
        edge_trim_samples=feature_set.edge_trim_samples,
        edge_trim_s=float(feature_set.edge_trim_s),
        standardize_mode=request.standardize_mode,
        covariance_type=request.covariance_type,
        state_count=request.state_count,
        excluded_constant_channel_count=fit_result.excluded_constant_channel_count,
        random_seed=request.random_seed,
        restart_count=request.restart_count,
        channels=cortical_channels,
        excluded_non_cortical_channels=excluded_non_cortical,
        total_bin_count=len(feature_set.bins),
        valid_bin_count=valid_cnt,
        unavailable_bin_count=len(feature_set.bins) - valid_cnt,
        valid_run_count=fit_result.valid_run_count,
        valid_duration_s=float(fit_result.valid_duration_s),
        coverage_ratio=float(fit_result.coverage_ratio),
        topomap_available=bool(fit_result.topomap_available),
        topomap_unavailable_reason=fit_result.topomap_unavailable_reason,
        convergence=GaussianHmmConvergenceDto(
            converged=True,
            n_iter_used=fit_result.n_iter_used,
            log_likelihood=float(fit_result.log_likelihood),
            n_params=fit_result.n_params,
            aic=float(fit_result.aic),
            bic=float(fit_result.bic),
            converged_restart_count=fit_result.converged_restart_count,
            restart_count=request.restart_count,
            best_seed=fit_result.best_seed,
        ),
        states=states_dto,
        bins=bin_dtos,
        learned_transition_matrix=[
            GaussianHmmTransitionRowDto(
                from_state_id=t.from_state_id,
                from_state_label=t.from_state_label,
                outgoing_count=t.outgoing_count,
                probabilities=t.probabilities,
                unavailable_reason=t.unavailable_reason,
            )
            for t in fit_result.learned_transitions
        ],
        empirical_transition_matrix=[
            GaussianHmmTransitionRowDto(
                from_state_id=t.from_state_id,
                from_state_label=t.from_state_label,
                outgoing_count=t.outgoing_count,
                probabilities=t.probabilities,
                unavailable_reason=t.unavailable_reason,
            )
            for t in fit_result.empirical_transitions
        ],
        candidate_k_diagnostics=[
            GaussianHmmCandidateKDto(**c) for c in fit_result.candidate_k_diagnostics
        ],
        stability=GaussianHmmStabilityDto(
            repeat_count=request.restart_count,
            converged_count=fit_result.converged_restart_count,
            seeds=fit_result.stability_seeds,
            ari_values=fit_result.ari_values,
            mean_ari=fit_result.mean_ari,
            min_ari=fit_result.min_ari,
        ),
        warnings=warnings,
        provenance={
            "recording_id": recording_id,
            "request_id": request_id,
            "source_identity": source_identity,
            "sfreq_hz": float(sfreq),
            "start_sample": grid.start_sample,
            "end_sample": grid.end_sample,
            "bin_samples": grid.bin_samples,
            "edge_trim_samples": feature_set.edge_trim_samples,
            "edge_trim_s": float(feature_set.edge_trim_s),
            "channel_order": cortical_channels,
            "excluded_non_cortical_channels": excluded_non_cortical,
            "montage_id": request.montage_id,
            "montage_name": montage_name,
            "effective_reference": effective_ref,
            "effective_evidence": effective_ev,
            "input_digest": effective_ev["input_digest"],
            "execution_snapshot": execution_snapshot,
            "electrode_geometry": electrode_geometry,
            "topomap_coordinate_source": "recording_geometry" if electrode_geometry else "standard_montage",
            "topomap_standard_montage": None if electrode_geometry else STANDARD_MONTAGE_NAME,
            "filter": {
                "low_hz": request.low_hz,
                "high_hz": request.high_hz,
                "notch_hz": request.notch_hz,
                "scope": "contiguous_clean_segments",
            },
            "preprocessing": request.preprocessing.model_dump(mode="json"),
            "quality_policy": "contiguous_clean_runs_lengths_segmented_no_gap_bridging",
            "hmm": {
                "model_family": GAUSSIAN_HMM_MODEL_FAMILY,
                "hmmlearn_version": str(HMMLEARN_VERSION),
                "state_count": request.state_count,
                "covariance_type": request.covariance_type,
                "n_iter": request.n_iter,
                "tol": request.tol,
                "min_covar": request.min_covar,
                "standardize_mode": request.standardize_mode,
                "channel_scaling": fit_result.channel_scaling,
                "random_seed": request.random_seed,
                "restart_count": request.restart_count,
                "converged_restart_count": fit_result.converged_restart_count,
                "best_seed": fit_result.best_seed,
                "convergence_rule": "finite_monotone_likelihood_plateau_not_iteration_budget",
                "emission_variance_semantics": "fitted_covariance_diagonal",
                "state_order": "occupancy_desc_empirical_mean_asc_centroid_first_member_model_parameters",
            },
            "algorithm_version": GAUSSIAN_HMM_ALGORITHM_VERSION,
            "implementation_version": implementation_version,
        },
    )
