"""Service orchestration, preprocessing alignment, and bounded cache for template source localization."""

from __future__ import annotations

from pathlib import Path
from threading import Event, RLock
from typing import Any, Callable

import numpy as np
from app.models.individual_source import IndividualSourceRequest, IndividualSourceResponse
from .individual_source_service import solve_individual

from app.models.source_localization import (
    SourceLocalizationGateResponse,
    SourceLocalizationRequest,
    SourceLocalizationResponse,
)
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.scientific.primitives import (
    APPROVED_DISPLAY_SURFACE_SHA256,
    DISPLAY_VERTEX_MAPPING_ID,
    SOURCE_LOCALIZATION_ALGORITHM_VERSION,
    SOURCE_MODEL_ID,
    SourceLocalizationUnavailableError,
    get_cached_source_model_gate_status,
    inspect_offline_source_model_assets,
    solve_template_sloreta,
    source_model_manifest_sha256,
)
from app.services.analysis.envelope_execution import EnvelopeAnalysisExecutionControl
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
from app.services.analysis.montage_formula_validation import resolve_ordered_template_channels
from app.services.analysis.source_localization_bands import (
    build_padded_valid_mask,
    build_source_localization_cache_key,
    build_window_artifact_mask,
    collect_source_warnings,
    compute_band_quality_policy,
    extract_artifact_removal_metadata,
    resolve_frequency_band,
)
from app.services.analysis.source_localization_response import (
    SourceLocalizationEvidenceBundle,
    build_source_localization_response,
)
from app.services.analysis.source_localization_sampling import (
    compute_resampling_ratio,
    resample_clean_runs_and_sample_slots,
    validate_and_slice_window,
)
from app.services.analysis.source_localization_solver_execution import (
    run_with_source_gate,
    solve_source_window,
)
MIN_CLEAN_SAMPLE_RATIO = 0.20


class SourceLocalizationRecordingNotFoundError(KeyError):
    """Raised strictly when require_recording fails to locate recording_id."""


class SourceLocalizationService:
    """Executes gated standard-template sLORETA estimation with bounded caching."""

    def __init__(
        self,
        recordings: Any,
        offline_preprocessing: Any,
        *,
        compute_coordinator: Any | None = None,
        asset_dir: Path | str | None = None,
        max_cache_entries: int = 12,
    ) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._coordinator = compute_coordinator
        self._asset_dir = asset_dir
        self._cache = GenerationBoundedResponseCache[SourceLocalizationResponse](max_cache_entries)

        self._request_lock = RLock()
        self._active_requests: dict[str, set[Event]] = {}

    def clear_caches(self) -> None:
        with self._request_lock:
            for requests in self._active_requests.values():
                for invalidated in requests:
                    invalidated.set()
            self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        with self._request_lock:
            for invalidated in self._active_requests.get(recording_id, ()):
                invalidated.set()
            return self._cache.invalidate_recording(recording_id)

    def get_gate_status(self, *, force_refresh: bool = False) -> SourceLocalizationGateResponse:
        payload = get_cached_source_model_gate_status(self._asset_dir, force_refresh=force_refresh)
        return SourceLocalizationGateResponse(**payload)

    @staticmethod
    def _build_cache_key(
        recording_id: str,
        source_identity: str,
        roles_sig: str,
        ordered_channels: list[str],
        verified_reference: str,
        montage_snapshot_sha256: str | None,
        request: SourceLocalizationRequest,
        gate_model_version: str,
        manifest_sha256: str,
    ) -> str:
        return build_source_localization_cache_key(
            algorithm_version=SOURCE_LOCALIZATION_ALGORITHM_VERSION,
            model_id=SOURCE_MODEL_ID,
            model_version=gate_model_version,
            manifest_sha256=manifest_sha256,
            vertex_mapping_id=DISPLAY_VERTEX_MAPPING_ID,
            display_surface_sha256=APPROVED_DISPLAY_SURFACE_SHA256,
            recording_id=recording_id,
            source_identity=source_identity,
            roles_sig=roles_sig,
            ordered_channels=ordered_channels,
            verified_reference=verified_reference,
            montage_snapshot_sha256=montage_snapshot_sha256,
            request_payload=request.model_dump(mode="json"),
        )

    def _run_pipeline(
        self,
        *,
        recording_id: str,
        target_recording: Any,
        request: SourceLocalizationRequest,
        request_id: str | None,
        model_version: str,
        manifest_sha256: str,
        solver_fn: Callable[..., Any],
        check_cancelled: Callable[[], None],
        use_cache: bool = True,
        verify_assets: Callable[[], None] = lambda: None,
        individual: IndividualSourceRequest | None = None,
    ) -> SourceLocalizationResponse | IndividualSourceResponse:
        """Shared preprocessing, exact sampling, solve, and response pipeline."""
        bad_spec, art_spec, rem_spec = request.preprocessing.to_specs()
        filters = ScientificFilterSpec(
            request.low_hz,
            request.high_hz,
            request.notch_hz,
            scope="contiguous_clean_segments",
        )
        prep_spec = OfflinePreprocessingSpec(
            filter_spec=filters,
            bad_channels=bad_spec,
            artifact_rejection=art_spec,
            artifact_removal=rem_spec,
        )
        control = EnvelopeAnalysisExecutionControl(check_cancelled, request_id, self._coordinator)
        with control.batch_chunk_lease():
            prepared = self._offline_preprocessing.prepare_continuous(
                target_recording,
                preprocessing_spec=prep_spec,
                execution_context=control,
                low_hz=request.low_hz,
                high_hz=request.high_hz,
                notch_hz=request.notch_hz,
                bad_channel_spec=bad_spec if bad_spec.is_active else None,
                artifact_rejection_spec=art_spec if art_spec.is_active else None,
                artifact_removal_spec=rem_spec if rem_spec.is_active else None,
            )
            check_cancelled()

            kept_indices, kept_names, label_map, excluded_channels, roles_sig, verified_ref, montage_sha = (
                resolve_ordered_template_channels(
                    self._recordings,
                    target_recording,
                    list(prepared.channel_names),
                    list(request.channel_names),
                    request.selected_reference,
                )
            )
            source_id = str(
                getattr(getattr(prepared, "contract", None), "identity", None)
                or getattr(prepared, "source_identity", "")
                or ""
            )
            cache_key = self._build_cache_key(
                recording_id,
                source_id,
                roles_sig,
                kept_names,
                verified_ref,
                montage_sha,
                request,
                model_version,
                manifest_sha256,
            )
            if use_cache and individual is None:
                with self._request_lock:
                    check_cancelled()
                    generation = self._cache.snapshot_generation()
                    hit = self._cache.get(cache_key, generation)
                if hit is not None:
                    hit.request_id = request_id
                    verify_assets()
                    check_cancelled()
                    return hit
            orig_sfreq = float(prepared.sfreq)
            total_samples = int(prepared.data.shape[0])
            start_sample, end_sample, actual_start_s, actual_end_s = validate_and_slice_window(
                total_samples, orig_sfreq, request.start_s, request.end_s
            )
            up, down, effective_sfreq, resampling_applied = compute_resampling_ratio(
                orig_sfreq, request.target_sfreq_hz, request.high_hz
            )

            sub_data = np.asarray(prepared.data[start_sample:end_sample, kept_indices], dtype=np.float64)
            finite_mask = np.all(np.isfinite(sub_data), axis=1)
            artifact_intervals = getattr(prepared, "artifact_intervals", ()) or ()
            annotated_mask = build_window_artifact_mask(
                artifact_intervals, kept_names, start_sample, len(sub_data)
            )
            annotated_ratio = float(np.mean(annotated_mask)) if len(annotated_mask) > 0 else 0.0
            valid_mask = finite_mask & (~annotated_mask if art_spec.policy == "reject" else True)
            clean_ratio = float(np.mean(valid_mask)) if len(valid_mask) > 0 else 0.0
            if clean_ratio < MIN_CLEAN_SAMPLE_RATIO or not np.any(valid_mask):
                raise SourceLocalizationUnavailableError(
                    "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
                    f"有效清洁样本比例不足（{clean_ratio * 100:.1f}% < 20.0%），无法生成可信源定位估计。",
                )

            band = resolve_frequency_band(request.frequency_band, request.low_hz, request.high_hz)
            policy = compute_band_quality_policy(band, request.notch_hz)
            padded_valid_mask, pad_start, _ = build_padded_valid_mask(
                prepared.data, kept_indices, artifact_intervals, kept_names,
                art_spec.policy == "reject", start_sample, end_sample, total_samples,
                orig_sfreq=orig_sfreq, edge_trim_s=policy.edge_trim_s,
                min_clean_run_s=policy.min_clean_run_s,
            )
            sampled_window = resample_clean_runs_and_sample_slots(
                sub_data, valid_mask, start_sample=start_sample, end_sample=end_sample,
                orig_sfreq=orig_sfreq, actual_start_s=actual_start_s, actual_end_s=actual_end_s,
                max_time_points=request.max_time_points, up=up, down=down,
                resampling_applied=resampling_applied, edge_trim_s=policy.edge_trim_s,
                min_clean_run_s=policy.min_clean_run_s, padded_valid_mask=padded_valid_mask,
                pad_start=pad_start, total_samples=total_samples, check_cancelled=check_cancelled,
            )
            effective_clean_duration_s = float(sampled_window.effective_clean_samples_orig) / orig_sfreq
            effective_sample_ratio = (
                float(sampled_window.effective_clean_samples_orig) / float(len(sub_data))
                if len(sub_data) > 0
                else 0.0
            )
            if not sampled_window.clean_runs or effective_sample_ratio < MIN_CLEAN_SAMPLE_RATIO:
                raise SourceLocalizationUnavailableError(
                    "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
                    f"{band.band_label} 边缘保护与碎片剔除后最终有效样本比例不足"
                    f"（{effective_sample_ratio * 100:.1f}% < 20.0%，原始清洁比例 {clean_ratio * 100:.1f}%），无法生成可信源定位估计。",
                )
            if effective_clean_duration_s < policy.min_effective_clean_duration_s:
                raise SourceLocalizationUnavailableError(
                    "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
                    f"{band.band_label} 有效干净时长不足（{effective_clean_duration_s:.1f} s < "
                    f"{policy.min_effective_clean_duration_s:.1f} s），请增大时间窗或检查坏段设置。",
                )
            slots = sampled_window.slots
            if individual is not None:
                response = solve_individual(
                    individual, recording_id, request_id, sampled_window, effective_sfreq,
                    [label_map[name] for name in kept_names], source_id, montage_sha, check_cancelled,
                )
                verify_assets()
                check_cancelled()
                return response
            result, window_summary = solve_source_window(
                solver_fn,
                sampled_window,
                effective_sfreq,
                kept_names,
                asset_dir=self._asset_dir,
                snr=request.snr,
                check_cancelled=check_cancelled,
            )
            check_cancelled()

            rem = extract_artifact_removal_metadata(prepared, rem_spec)
            warnings = collect_source_warnings(excluded_channels, policy, slots)

            evidence = SourceLocalizationEvidenceBundle(
                verified_reference=verified_ref, montage_snapshot_sha256=montage_sha,
                channel_label_map=label_map, excluded_channels=excluded_channels,
                effective_start_s=actual_start_s, effective_end_s=actual_end_s,
                frequency_band_id=band.band_id, frequency_band_label=band.band_label,
                effective_clean_duration_s=effective_clean_duration_s, edge_trim_s=policy.edge_trim_s,
                bad_channel_policy=bad_spec.policy if bad_spec.is_active else "none",
                artifact_rejection_policy=art_spec.policy if art_spec.is_active else "none",
                artifact_removal_requested=rem["requested"], artifact_removal_method=rem["method"],
                artifact_removal_applied=rem["applied"], artifact_removal_reason=rem["reason"],
                ica_applied=rem["ica_applied"], ica_review_model_fingerprint=rem["ica_model_fp"],
                ica_decision_digest=rem["ica_decision_digest"], preprocessing_identity=source_id,
                source_recording_sha256=getattr(target_recording, "source_sha256", None),
                original_sfreq_hz=orig_sfreq, effective_sfreq_hz=effective_sfreq,
                resampling_applied=resampling_applied, clean_sample_ratio=clean_ratio,
                effective_sample_ratio=effective_sample_ratio, annotated_artifact_ratio=annotated_ratio, model_version=model_version,
                manifest_sha256=manifest_sha256, warnings=warnings,
            )
            response = build_source_localization_response(
                recording_id=recording_id,
                request_id=request_id,
                request=request,
                result=result,
                window_summary=window_summary,
                asset_dir=self._asset_dir,
                slots=slots,
                evidence=evidence,
                check_cancelled=check_cancelled,
            )
            if use_cache:
                verify_assets()
                with self._request_lock:
                    check_cancelled()
                    self._cache.put_if_current(cache_key, recording_id, generation, response)
            return response

    def analyze(
        self,
        recording_id: str,
        request: SourceLocalizationRequest | IndividualSourceRequest,
        *,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> SourceLocalizationResponse | IndividualSourceResponse:
        invalidated = Event()
        with self._request_lock:
            self._active_requests.setdefault(recording_id, set()).add(invalidated)

        def check_current() -> None:
            check_cancelled()
            if invalidated.is_set():
                raise SourceLocalizationUnavailableError(
                    "SOURCE_LOCALIZATION_INPUT_INVALIDATED", "分析期间录音或缓存已失效，请重新请求。"
                )

        try:
            return self._analyze_current(recording_id, request, request_id, check_current)
        finally:
            with self._request_lock:
                active = self._active_requests[recording_id]
                active.remove(invalidated)
                if not active:
                    del self._active_requests[recording_id]

    def _analyze_current(
        self, recording_id: str, request: SourceLocalizationRequest | IndividualSourceRequest,
        request_id: str | None, check_cancelled: Callable[[], None],
    ) -> SourceLocalizationResponse | IndividualSourceResponse:
        check_cancelled()
        individual = request if isinstance(request, IndividualSourceRequest) else None
        if individual is not None:
            request = individual.analysis
        else:
            gate = inspect_offline_source_model_assets(self._asset_dir)
            if not bool(gate.get("available")):
                raise SourceLocalizationUnavailableError(str(gate["code"]), str(gate["message"]))

        try:
            recording = self._recordings.require_recording(recording_id)
        except KeyError as exc:
            raise SourceLocalizationRecordingNotFoundError(recording_id) from exc

        try:
            target_recording = self._recordings.select_analysis_montage(recording, request.montage_id)
        except (KeyError, ValueError, LookupError) as exc:
            raise SourceLocalizationUnavailableError(
                "SOURCE_LOCALIZATION_MONTAGE_NOT_FOUND",
                f"无法解析指定的分析导联方案：{request.montage_id}",
            ) from exc

        if individual is not None:
            # Subject-specific anatomy is independently gated by its reviewed bundle;
            # the unrelated fsaverage approval gate must not block this solver.
            return self._run_pipeline(
                recording_id=recording_id,
                target_recording=target_recording,
                request=request,
                request_id=request_id,
                model_version="individual-sloreta-v1",
                manifest_sha256="",
                solver_fn=solve_template_sloreta,
                check_cancelled=check_cancelled,
                individual=individual,
            )

        model_version = str(gate.get("model_version") or "v1")
        manifest_sha = str(gate.get("manifest_sha256") or source_model_manifest_sha256(self._asset_dir))

        response = run_with_source_gate(gate, lambda verify: self._run_pipeline(
            recording_id=recording_id, target_recording=target_recording, request=request,
            request_id=request_id,
            model_version=model_version,
            manifest_sha256=manifest_sha,
            solver_fn=solve_template_sloreta,
            check_cancelled=check_cancelled,
            verify_assets=verify,
            individual=individual,
        ), inspect_offline_source_model_assets, self._asset_dir)
        check_cancelled()
        return response

    def run_offline_trial_pipeline(
        self,
        recording_id: str,
        request: SourceLocalizationRequest,
        *,
        solver_fn: Callable[..., Any],
        model_version: str = "v1-offline-trial",
        manifest_sha256: str = "",
    ) -> SourceLocalizationResponse:
        """Offline-only helper sharing the exact production preprocessing/sampling pipeline."""
        recording = self._recordings.require_recording(recording_id)
        target_recording = self._recordings.select_analysis_montage(recording, request.montage_id)
        return self._run_pipeline(
            recording_id=recording_id, target_recording=target_recording, request=request,
            request_id="offline-trial",
            model_version=model_version,
            manifest_sha256=manifest_sha256 or source_model_manifest_sha256(self._asset_dir),
            solver_fn=solver_fn,
            check_cancelled=lambda: None,
            use_cache=False,
        )
