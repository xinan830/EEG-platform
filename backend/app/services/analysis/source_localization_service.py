"""Service orchestration, preprocessing alignment, and bounded cache for template source localization."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import Event, RLock
from typing import Any, Callable

import numpy as np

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
from app.services.analysis.source_localization_response import (
    SourceLocalizationEvidenceBundle,
    build_source_localization_response,
)
from app.services.analysis.source_localization_sampling import (
    compute_resampling_ratio,
    resample_clean_runs_and_sample_slots,
    validate_and_slice_window,
)
from app.services.analysis.source_localization_solver_execution import execute_source_solve, run_with_source_gate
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
        payload = json.dumps(
            {
                "algo": SOURCE_LOCALIZATION_ALGORITHM_VERSION,
                "model_id": SOURCE_MODEL_ID,
                "model_version": gate_model_version,
                "manifest_sha256": manifest_sha256,
                "vertex_mapping_id": DISPLAY_VERTEX_MAPPING_ID,
                "display_surface_sha256": APPROVED_DISPLAY_SURFACE_SHA256,
                "rec": recording_id,
                "src": source_identity,
                "roles": roles_sig,
                "channels": ordered_channels,
                "verified_ref": verified_reference,
                "montage_sha": montage_snapshot_sha256 or "",
                "req": request.model_dump(mode="json"),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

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
    ) -> SourceLocalizationResponse:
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
            if use_cache:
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
            annotated_mask = np.zeros(len(sub_data), dtype=bool)
            kept_fold = {c.casefold() for c in kept_names}
            for seg in getattr(prepared, "artifact_intervals", ()) or ():
                seg_chs = {str(c).casefold() for c in (getattr(seg, "channels", ()) or ())}
                if seg_chs and not (seg_chs & kept_fold):
                    continue
                rel_s = max(0, int(seg.start_sample) - start_sample)
                rel_e = min(len(sub_data), int(seg.end_sample) - start_sample)
                if rel_e > rel_s:
                    annotated_mask[rel_s:rel_e] = True

            annotated_ratio = float(np.mean(annotated_mask)) if len(annotated_mask) > 0 else 0.0
            valid_mask = finite_mask & (~annotated_mask if art_spec.policy == "reject" else True)
            clean_ratio = float(np.mean(valid_mask)) if len(valid_mask) > 0 else 0.0
            if clean_ratio < MIN_CLEAN_SAMPLE_RATIO or not np.any(valid_mask):
                raise SourceLocalizationUnavailableError(
                    "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
                    f"有效清洁样本比例不足（{clean_ratio * 100:.1f}% < 20.0%），无法生成可信源定位估计。",
                )

            slots, valid_vectors = resample_clean_runs_and_sample_slots(
                sub_data,
                valid_mask,
                start_sample=start_sample,
                end_sample=end_sample,
                orig_sfreq=orig_sfreq,
                actual_start_s=actual_start_s,
                actual_end_s=actual_end_s,
                max_time_points=request.max_time_points,
                up=up,
                down=down,
                resampling_applied=resampling_applied,
                check_cancelled=check_cancelled,
            )
            if not valid_vectors:
                raise SourceLocalizationUnavailableError(
                    "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
                    "所有采样时间帧均位于坏段或非有限样本间隙内，无法求解源定位。",
                )

            check_cancelled()
            frame_matrix_v = np.stack(valid_vectors, axis=0)
            result = execute_source_solve(solver_fn,
                frame_matrix_v,
                effective_sfreq,
                kept_names,
                asset_dir=self._asset_dir,
                snr=request.snr,
                check_cancelled=check_cancelled,
            )
            check_cancelled()

            # Display frames are sparse; summarize every valid resampled sample.
            from scipy.signal import resample_poly
            from app.services.analysis.source_localization_sampling import contiguous_true_runs
            summary_sum = None
            summary_count = 0
            for run_start, run_end in contiguous_true_runs(valid_mask):
                check_cancelled()
                if resampling_applied and run_end - run_start < max(8, 2 * down):
                    continue
                run = sub_data[run_start:run_end]
                if resampling_applied:
                    run = resample_poly(run, up, down, axis=0, padtype="line")
                for offset in range(0, len(run), 128):
                    check_cancelled()
                    chunk = run[offset:offset + 128]
                    partial = execute_source_solve(solver_fn, chunk, effective_sfreq, kept_names, asset_dir=self._asset_dir,
                                        snr=request.snr, check_cancelled=check_cancelled)
                    values = np.sum(partial.scores, axis=1, dtype=np.float64)
                    summary_sum = values if summary_sum is None else summary_sum + values
                    summary_count += len(chunk)
            if not summary_count:
                raise SourceLocalizationUnavailableError("SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA", "没有可用于汇总的有效样本。")
            summary_vec = summary_sum / summary_count

            rem_ev = getattr(prepared, "artifact_removal_evidence", None) or {}
            rem_method = str(rem_ev.get("method") or (rem_spec.method if rem_spec.is_active else "none"))
            rem_applied = bool(rem_ev.get("applied", False))
            rem_status = rem_ev.get("status")
            rem_reason = str(rem_status) if rem_status and not rem_applied else None
            ica_applied = rem_applied and rem_method == "ica_infomax"
            ica_model_fp = str(rem_ev["ica_fit_fingerprint"]) if rem_ev.get("ica_fit_fingerprint") else None
            ica_decision_digest = str(rem_ev["decision_digest"]) if rem_ev.get("decision_digest") else None

            warnings: list[str] = []
            if excluded_channels:
                warnings.append(f"已排除非皮层/非标准通道：{', '.join(excluded_channels)}")
            if any(not s.available for s in slots):
                warnings.append("部分采样时刻位于坏段或无效样本间隙，已保持不可用且未插值填充。")

            evidence = SourceLocalizationEvidenceBundle(
                verified_reference=verified_ref,
                montage_snapshot_sha256=montage_sha,
                channel_label_map=label_map,
                excluded_channels=excluded_channels,
                effective_start_s=actual_start_s,
                effective_end_s=actual_end_s,
                bad_channel_policy=bad_spec.policy if bad_spec.is_active else "none",
                artifact_rejection_policy=art_spec.policy if art_spec.is_active else "none",
                artifact_removal_requested=rem_spec.method if rem_spec.is_active else "none",
                artifact_removal_method=rem_method,
                artifact_removal_applied=rem_applied,
                artifact_removal_reason=rem_reason,
                ica_applied=ica_applied,
                ica_review_model_fingerprint=ica_model_fp,
                ica_decision_digest=ica_decision_digest,
                preprocessing_identity=source_id,
                source_recording_sha256=getattr(target_recording, "source_sha256", None),
                original_sfreq_hz=orig_sfreq,
                effective_sfreq_hz=effective_sfreq,
                resampling_applied=resampling_applied,
                clean_sample_ratio=clean_ratio,
                annotated_artifact_ratio=annotated_ratio,
                model_version=model_version,
                manifest_sha256=manifest_sha256,
                warnings=warnings,
            )
            response = build_source_localization_response(
                recording_id=recording_id,
                request_id=request_id,
                request=request,
                result=result,
                summary_vec=summary_vec,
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
        request: SourceLocalizationRequest,
        *,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> SourceLocalizationResponse:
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
        self, recording_id: str, request: SourceLocalizationRequest,
        request_id: str | None, check_cancelled: Callable[[], None],
    ) -> SourceLocalizationResponse:
        check_cancelled()

        gate = inspect_offline_source_model_assets(self._asset_dir)
        if not bool(gate.get("available")):
            raise SourceLocalizationUnavailableError(str(gate["code"]), str(gate["message"]))
        model_version = str(gate.get("model_version") or "v1")
        manifest_sha = str(gate.get("manifest_sha256") or source_model_manifest_sha256(self._asset_dir))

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

        response = run_with_source_gate(gate, lambda verify: self._run_pipeline(
            recording_id=recording_id, target_recording=target_recording, request=request,
            request_id=request_id,
            model_version=model_version,
            manifest_sha256=manifest_sha,
            solver_fn=solve_template_sloreta,
            check_cancelled=check_cancelled,
            verify_assets=verify,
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
