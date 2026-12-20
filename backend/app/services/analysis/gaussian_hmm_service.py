"""Service orchestration, compute coordination, and deep-copy caching for EEG Gaussian-HMM."""

from __future__ import annotations

from typing import Any, Callable

from app.models.gaussian_hmm import GaussianHmmAnalyzeRequest, GaussianHmmAnalyzeResponse
from app.scientific.primitives import (
    GAUSSIAN_HMM_ALGORITHM_VERSION,
    MIN_ENVELOPE_CHANNELS,
    GaussianHmmUnavailableError,
    fit_gaussian_hmm,
)
from app.services.analysis.envelope_execution import EnvelopeAnalysisExecutionControl
from app.services.analysis.envelope_preparation import (
    IMPLEMENTATION_IDENTITY,
    extract_envelope_input,
    prepare_envelope_input,
)
from app.services.analysis.gaussian_hmm_response import build_gaussian_hmm_response
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache


class GaussianHmmService:
    """Computes observation-space Gaussian-HMM with bounded cache and compute coordination."""

    def __init__(
        self,
        recordings: Any,
        offline_preprocessing: Any,
        *,
        compute_coordinator: Any | None = None,
        max_cache_entries: int = 16,
    ) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._coordinator = compute_coordinator
        self._cache = GenerationBoundedResponseCache[GaussianHmmAnalyzeResponse](max_cache_entries)

    def clear_caches(self) -> None:
        self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        return self._cache.invalidate_recording(recording_id)

    def analyze(
        self,
        recording_id: str,
        request: GaussianHmmAnalyzeRequest,
        *,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> GaussianHmmAnalyzeResponse:
        check_cancelled()
        gen = self._cache.snapshot_generation()
        control = EnvelopeAnalysisExecutionControl(check_cancelled, request_id, self._coordinator)
        inputs = prepare_envelope_input(
            self._recordings, self._offline_preprocessing, recording_id, request, control,
        )
        if len(inputs.channels) < MIN_ENVELOPE_CHANNELS:
            raise GaussianHmmUnavailableError(
                "INSUFFICIENT_CORTICAL_CHANNELS",
                f"去除非皮层参考导联后不足 {MIN_ENVELOPE_CHANNELS} 个有效通道，无法拟合 Gaussian-HMM。",
            )

        cache_key = inputs.cache_key(GAUSSIAN_HMM_ALGORITHM_VERSION, recording_id, request)
        hit = self._cache.get(cache_key, gen)
        if hit is not None:
            hit.provenance["request_id"] = request_id
            if isinstance(hit.provenance.get("effective_evidence"), dict):
                hit.provenance["effective_evidence"]["request_id"] = request_id
            check_cancelled()
            return hit

        grid, feature_set, topomap_geom = extract_envelope_input(inputs, request, control)
        fit_result = fit_gaussian_hmm(
            feature_set,
            state_count=request.state_count,
            standardize_mode=request.standardize_mode,
            covariance_type=request.covariance_type,
            n_iter=request.n_iter,
            tol=request.tol,
            min_covar=request.min_covar,
            random_seed=request.random_seed,
            restart_count=request.restart_count,
            compute_candidate_k=request.compute_candidate_k,
            effective_bin_s=grid.effective_bin_s,
            topomap_geometry=topomap_geom,
            check_cancelled=check_cancelled,
            batch_chunk_lease=control.batch_chunk_lease,
        )
        check_cancelled()
        warnings: list[str] = []
        if not inputs.cleaning_active:
            warnings.append("当前未启用坏导/坏段/ICA 清洗，伪迹可能影响 Gaussian-HMM 状态估计。")
        if fit_result.coverage_ratio < 0.70:
            warnings.append(f"有效连续序列覆盖率偏低 ({fit_result.coverage_ratio * 100:.1f}%)，请谨慎解读状态占比与转移。")
        if fit_result.converged_restart_count < request.restart_count:
            warnings.append(f"仅 {fit_result.converged_restart_count}/{request.restart_count} 次重启收敛。")

        response = build_gaussian_hmm_response(
            recording_id=recording_id,
            request_id=request_id,
            implementation_version=IMPLEMENTATION_IDENTITY,
            source_identity=inputs.source_id,
            source_sha256=inputs.source_sha256,
            montage_name=inputs.montage_name,
            effective_ref=inputs.effective_ref,
            electrode_geometry=inputs.geometry,
            sfreq=float(inputs.prepared.sfreq),
            total_samples=int(inputs.prepared.data.shape[0]),
            cortical_channels=inputs.channels,
            excluded_non_cortical=inputs.excluded,
            request=request,
            grid=grid,
            feature_set=feature_set,
            fit_result=fit_result,
            warnings=warnings,
        )
        check_cancelled()
        cached_response = self._cache.copy_value(response)
        check_cancelled()
        self._cache.put_snapshot_if_current(cache_key, recording_id, gen, cached_response)
        check_cancelled()
        return response
