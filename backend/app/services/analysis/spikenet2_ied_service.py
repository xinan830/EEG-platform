"""Orchestration service for offline SpikeNet2 IED candidate screening and human review."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, RLock
from typing import Any, Callable, Sequence
from uuid import uuid4

from app.services.recordings.physiological_channel_identity import VOLTAGE_UNITS
from app.services.recordings.recording_channel_roles import resolve_recording_roles
from app.services.recordings.imported_analysis_signals import imported_source_channel_labels
from app.core.provenance import sha256_json
from app.models.spikenet2_ied import (
    SpikeNet2CandidatePageResponse,
    SpikeNet2CandidateVersionDto,
    SpikeNet2CreateCandidateVersionRequest,
    SpikeNet2CreateRunRequest,
    SpikeNet2EligibilityIssueDto,
    SpikeNet2EligibilityResponse,
    SpikeNet2ExportResponse,
    SpikeNet2ModelAvailabilityDto,
    SpikeNet2ReviewPatchRequest,
    SpikeNet2ReviewRevisionDto,
    SpikeNet2RunResponse,
    SpikeNet2WindowScoreDto,
)
from app.persistence.repositories.spikenet2_ied import SpikeNet2IedRepository
from app.scientific.contracts.spikenet2_ied import (
    SPIKENET2_CONTRACT_VERSION,
    SPIKENET2_FILTERED_CONTRACT,
    SPIKENET2_MODEL_SFREQ_HZ,
    SPIKENET2_QUALITY_RULES_VERSION,
    SPIKENET2_TRIAL_STEP_SAMPLES,
    SPIKENET2_WINDOW_DURATION_S,
    SPIKENET2_WINDOW_SAMPLES,
    SpikeNet2ChannelMapping,
    SpikeNet2EligibilityIssue,
    SpikeNet2ModelStatus,
)
from app.scientific.primitives import (
    SpikeNet2OnnxEngine,
    acquisition_reference_issue,
    inspect_spikenet2_model,
    plan_spikenet2_grid_windows,
    reset_spikenet2_runtime_cache,
    resolve_spikenet2_19_channels,
    resolve_spikenet2_resample_ratio,
)
from app.services.analysis.spikenet2_review_ops import (
    apply_review_patch,
    reuse_scored_run,
    build_window_scores_page,
    export_candidate_version_payload,
    query_candidates_page_dto,
    rebuild_candidate_version,
    write_event_marker,
)
from app.services.analysis.spikenet2_scan_runner import (
    DEFAULT_GENERATION_THRESHOLD,
    DEFAULT_MAX_SUPPRESSED_CHANNELS,
    DEFAULT_MERGE_GAP_S,
    build_candidate_events_payload,
    collect_bad_marker_intervals,
    execute_spikenet2_scan,
)
from app.services.analysis.spikenet2_score_cache import SpikeNet2ScoreCache
from app.services.analysis.spikenet2_snapshot import build_spikenet2_execution_snapshot


class SpikeNet2DomainError(RuntimeError):
    """Transport-agnostic domain error mapped to HTTP status codes by the API layer."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = int(status_code)


def _model_status_dto(status: SpikeNet2ModelStatus) -> SpikeNet2ModelAvailabilityDto:
    return SpikeNet2ModelAvailabilityDto(
        available=status.available, code=status.code, message=status.message,
        contract_version=status.contract_version, model_id=status.model_id,
        model_version=status.model_version, onnx_sha256=status.onnx_sha256,
        source_ckpt_sha256=status.source_ckpt_sha256, manifest_sha256=status.manifest_sha256,
        onnxruntime_version=status.onnxruntime_version,
        local_research_approved=status.local_research_approved,
        redistribution_allowed=status.redistribution_allowed,
        self_test_passed=status.self_test_passed,
    )


class SpikeNet2IedService:
    """Owns eligibility, chunked background scans, score caching, candidates, and review."""

    def __init__(
        self, recordings: Any, database_path: Path, storage_dir: Path, *,
        event_marker_service: Any = None, model_dir: Path | None = None,
        engine_factory: Callable[[], Any] | None = None, chunk_duration_s: float = 60.0,
        batch_size: int = 64, step_samples: int = SPIKENET2_TRIAL_STEP_SAMPLES,
    ) -> None:
        self._recordings = recordings
        self._repo = SpikeNet2IedRepository(database_path)
        self._score_cache = SpikeNet2ScoreCache(storage_dir)
        self._event_markers = event_marker_service
        self._model_dir = model_dir
        self._engine_factory = engine_factory
        self._chunk_duration_s = float(chunk_duration_s)
        self._batch_size = int(batch_size)
        self._step_samples = int(step_samples)
        self._lock = RLock()
        self._generations: dict[str, int] = {}
        self._cancel_events: dict[str, Event] = {}
        self._run_recordings: dict[str, str] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="spikenet2-scan")
        self._closed = False
        self._repo.mark_interrupted_runs_failed()
        self._score_cache.cleanup_stale_temp_files()

    def _require_recording(self, recording_id: str):
        try:
            return self._recordings.require_recording(recording_id)
        except Exception as exc:
            raise SpikeNet2DomainError("RECORDING_NOT_FOUND", f"未找到录音：{recording_id}", 404) from exc

    def _inspect_eligibility_internal(
        self, recording_id: str, *, run_model_self_test: bool = True,
    ) -> tuple[Any, SpikeNet2ChannelMapping | None, list[SpikeNet2EligibilityIssue], SpikeNet2ModelStatus, float, float, str | None, tuple]:
        recording = self._require_recording(recording_id)
        issues: list[SpikeNet2EligibilityIssue] = []
        mapping: SpikeNet2ChannelMapping | None = None
        with self._recordings.open_access_session(
            recording, raw_unprojected=True, scientific_channels=True,
        ) as session:
            sfreq = float(getattr(session, "sampling_rate_hz", getattr(session, "sfreq", 0.0)))
            duration_s = (session.sample_count / sfreq) if sfreq > 0 else 0.0
            try:
                resolve_spikenet2_resample_ratio(sfreq)
            except ValueError as exc:
                msg = str(exc)
                issues.append(SpikeNet2EligibilityIssue(code=msg.split(":", 1)[0] if ":" in msg else "SPIKENET2_SFREQ_UNSUPPORTED", message=msg))
            if duration_s < SPIKENET2_WINDOW_DURATION_S:
                issues.append(SpikeNet2EligibilityIssue(
                    code="SPIKENET2_RECORDING_TOO_SHORT",
                    message=f"录音时长不足 1 秒（当前 {duration_s:.3f} s），无法构成完整模型窗口。",
                ))
            units = {name: "V" for name in session.channel_names}
            annotations = getattr(session, "rejected_annotations", ())
            view = getattr(getattr(session, "identity", None), "signal_view_sha256", None)
            roles = None
            if hasattr(recording, "extension"):
                rows = resolve_recording_roles(self._recordings.storage_dir, recording)
                lookup = {r.name.casefold(): r for r in rows}
                if (recording.extension != ".wpf" and recording.import_channel_configuration_snapshot_json
                        and recording.import_channel_column_mapping_json):
                    source_names = imported_source_channel_labels(recording)
                    lookup = {source_names[r.source_column].casefold(): r for r in rows}
                roles = {n: lookup[n.casefold()].identity.primary_type if n.casefold() in lookup
                         else "unconfirmed" for n in session.channel_names}
                # RecordingAccessSession converts supported physical voltage units to V.
                units = {n: "V" for n in session.channel_names
                         if n.casefold() in lookup and lookup[n.casefold()].unit in VOLTAGE_UNITS}
            mapping, ch_issues = resolve_spikenet2_19_channels(
                session.channel_names, unit_by_channel=units, channel_roles=roles,
            )
            issues.extend(ch_issues)
            if mapping and hasattr(recording, "extension"):
                issue = acquisition_reference_issue([lookup[name.casefold()].name for name in mapping.source_names])
                if issue:
                    issues.append(issue)
        model_status = inspect_spikenet2_model(self._model_dir, run_self_test=run_model_self_test)
        return recording, mapping, issues, model_status, sfreq, duration_s, view, annotations

    def check_eligibility(self, recording_id: str, *, run_model_self_test: bool = True) -> SpikeNet2EligibilityResponse:
        recording, mapping, issues, model_status, sfreq, duration_s, view, annotations = self._inspect_eligibility_internal(
            recording_id, run_model_self_test=run_model_self_test,
        )
        return SpikeNet2EligibilityResponse(
            recording_id=recording.id,
            is_eligible=bool(not issues and mapping is not None and (model_status.available or self._engine_factory is not None)),
            contract_version=SPIKENET2_CONTRACT_VERSION, fixed_sfreq_hz=SPIKENET2_MODEL_SFREQ_HZ,
            fixed_window_samples=SPIKENET2_WINDOW_SAMPLES, default_step_samples=self._step_samples,
            source_sfreq_hz=sfreq, duration_s=duration_s,
            canonical_channels=list(mapping.canonical_channels) if mapping else [],
            mapped_source_channels=list(mapping.source_names) if mapping else [],
            alias_map=dict(mapping.alias_map) if mapping else {},
            excluded_channels=list(mapping.excluded_channels) if mapping else [],
            issues=[SpikeNet2EligibilityIssueDto(code=i.code, message=i.message, channels=list(i.channels)) for i in issues],
            model=_model_status_dto(model_status),
        )

    def start_run(
        self, recording_id: str, req: SpikeNet2CreateRunRequest, *,
        quality_rejection_intervals: Sequence[tuple[float, float]] = (),
        quality_mask_version: str = SPIKENET2_QUALITY_RULES_VERSION,
    ) -> SpikeNet2RunResponse:
        with self._lock:
            if self._closed:
                raise SpikeNet2DomainError("SPIKENET2_SERVICE_CLOSED", "SpikeNet2 服务正在关闭。", 503)
        recording, mapping, issues, model_status, sfreq, duration_s, view, annotations = self._inspect_eligibility_internal(
            recording_id, run_model_self_test=(self._engine_factory is None),
        )
        if req.shared_reference_confirmed or req.assume_shared_reference:
            issues = [i for i in issues if i.code != "SPIKENET2_CONFIRM_REFERENCE"]
        if issues or mapping is None:
            first = issues[0] if issues else SpikeNet2EligibilityIssue("SPIKENET2_INELIGIBLE", "录音不满足输入契约。")
            raise SpikeNet2DomainError(first.code, first.message, 422)
        if not model_status.available and self._engine_factory is None:
            raise SpikeNet2DomainError(model_status.code, model_status.message, 503)

        req_start = 0.0 if req.start_s is None else float(req.start_s)
        req_end = duration_s if req.end_s is None else min(float(req.end_s), duration_s)
        total_samples = int(round(duration_s * sfreq))
        windows = plan_spikenet2_grid_windows(
            req_start, req_end, sfreq_hz=sfreq, total_samples=total_samples, step_samples=self._step_samples,
        )
        if not windows:
            raise SpikeNet2DomainError("SPIKENET2_NO_COMPLETE_WINDOWS", "指定时间范围不足以形成任何完整的 1 秒 128 Hz 模型窗口。", 422)

        rejects = [*annotations, *quality_rejection_intervals, *collect_bad_marker_intervals(self._event_markers, recording_id)]
        sorted_rejects = sorted((float(s), float(e)) for s, e in rejects if e > s)
        model_version = model_status.model_version or ("injected-test-engine" if self._engine_factory else None)
        onnx_sha = model_status.onnx_sha256 or ("0" * 64 if self._engine_factory else None)
        if req.bandpass_notch and sfreq <= 140:
            raise SpikeNet2DomainError("SPIKENET2_FILTER_SFREQ", "专用滤波要求原始采样率高于 140 Hz。", 422)
        contract = SPIKENET2_FILTERED_CONTRACT if req.bandpass_notch else SPIKENET2_CONTRACT_VERSION
        inference_key = sha256_json({
            "confirmed_reference": req.shared_reference_confirmed,
            "view": view, "resampling": "poly-edge-v2",
            "column_map": getattr(recording, "import_channel_column_mapping_json", None),
            "calibration": getattr(recording, "import_physical_range_overrides_json", None),
            "manifest": model_status.manifest_sha256, "runtime": model_status.onnxruntime_version,
            "source_sha256": getattr(recording, "source_sha256", ""),
            "import_version": getattr(recording, "import_version", ""),
            "sfreq_hz": sfreq, "canonical_source_names": list(mapping.source_names),
            "unit_signature": "float64:V->uV:1e6", "quality_mask_version": quality_mask_version,
            "quality_rejection_intervals": sorted_rejects,
            "actual_start_sample": windows[0].raw_start_sample, "actual_end_sample": windows[-1].raw_end_sample,
            "contract_version": contract, "model_version": model_version,
            "onnx_sha256": onnx_sha, "step_samples": self._step_samples,
        })

        with self._lock:
            existing = reuse_scored_run(self._repo, self._score_cache, recording_id, inference_key, req, SpikeNet2DomainError)
            if existing is not None:
                return SpikeNet2RunResponse.model_validate({**existing, "execution_snapshot": build_spikenet2_execution_snapshot(existing)})
            run_id = f"ied_{uuid4().hex[:16]}"
            created = self._repo.create_run(
                run_id=run_id, recording_id=recording_id, requested_start_s=req.start_s,
                requested_end_s=req.end_s, actual_start_s=windows[0].start_s, actual_end_s=windows[-1].end_s,
                actual_start_sample=windows[0].raw_start_sample, actual_end_sample=windows[-1].raw_end_sample,
                inference_key=inference_key, contract_version=contract,
                model_version=model_version, onnx_sha256=onnx_sha, quality_mask_version=quality_mask_version,
                source_sha256=getattr(recording, "source_sha256", None), original_sfreq_hz=sfreq,
            )
            gen = self._generations.get(recording_id, 0)
            cancel_event = Event()
            self._cancel_events[run_id] = cancel_event
            self._run_recordings[run_id] = recording_id
            self._executor.submit(
                self._run_worker, recording, mapping, windows, sfreq, total_samples,
                sorted_rejects, run_id, gen, cancel_event, view, model_status.manifest_sha256,
                req.bandpass_notch, req.split_peaks,
            )
            snap = build_spikenet2_execution_snapshot(created)
            return SpikeNet2RunResponse.model_validate({**created, "execution_snapshot": snap})

    def _is_epoch_valid(self, recording_id: str, gen: int) -> bool:
        with self._lock:
            return not self._closed and self._generations.get(recording_id, 0) == gen

    def _run_worker(
        self, recording: Any, mapping: SpikeNet2ChannelMapping, windows: tuple,
        sfreq: float, total_samples: int, rejects: list[tuple[float, float]],
        run_id: str, gen: int, cancel_event: Event, view: str | None, manifest_sha: str | None,
        bandpass_notch: bool, split_peaks: bool,
    ) -> None:
        recording_id = recording.id
        try:
            if cancel_event.is_set() or not self._is_epoch_valid(recording_id, gen):
                return
            self._repo.update_run_progress(run_id, status="running", progress=0.0)
            engine = self._engine_factory() if self._engine_factory else SpikeNet2OnnxEngine(self._model_dir)
            with self._recordings.open_access_session(
                recording, raw_unprojected=True, scientific_channels=True,
            ) as session:
                if getattr(getattr(session, "identity", None), "signal_view_sha256", None) != view:
                    raise ValueError("输入身份发生变化，请重新扫描")
                if self._engine_factory is None and engine.status.manifest_sha256 != manifest_sha:
                    raise ValueError("模型发生变化，请重新扫描")
                result = execute_spikenet2_scan(
                    access_session=session, mapping=mapping, windows=windows,
                    sfreq_hz=sfreq, total_samples=total_samples, quality_rejection_intervals=rejects,
                    engine=engine, chunk_duration_s=self._chunk_duration_s, batch_size=self._batch_size,
                    cancel_event=cancel_event,
                    bandpass_notch=bandpass_notch,
                    is_epoch_valid=lambda: self._is_epoch_valid(recording_id, gen),
                    on_progress=lambda p: self._repo.update_run_progress(run_id, status="running", progress=p),
                )
            if result is None or cancel_event.is_set() or not self._is_epoch_valid(recording_id, gen):
                return
            scored_windows, excluded_reasons, valid_coverage_s = result
            valid_count = sum(1 for w in scored_windows if w.is_valid)
            with self._lock:
                if cancel_event.is_set() or not self._is_epoch_valid(recording_id, gen) or self._repo.get_run(recording_id, run_id) is None:
                    return
                self._score_cache.write_atomic(recording_id, run_id, scored_windows)
                events, cov_s, cov_min, rules_ver = build_candidate_events_payload(
                    scored_windows, generation_threshold=DEFAULT_GENERATION_THRESHOLD,
                    split_peaks=split_peaks,
                    merge_gap_s=DEFAULT_MERGE_GAP_S, max_suppressed_channels=DEFAULT_MAX_SUPPRESSED_CHANNELS,
                )
                self._repo.create_candidate_version_with_events(
                    version_id=f"ver_{uuid4().hex[:16]}", run_id=run_id, recording_id=recording_id,
                    rules_version=rules_ver, generation_threshold=DEFAULT_GENERATION_THRESHOLD,
                    merge_gap_s=DEFAULT_MERGE_GAP_S, max_suppressed_channels=DEFAULT_MAX_SUPPRESSED_CHANNELS,
                    valid_coverage_s=cov_s, valid_coverage_min=cov_min, events=events,
                    completion=(valid_count, len(scored_windows) - valid_count, excluded_reasons),
                )
        except Exception as exc:
            if not cancel_event.is_set() and self._is_epoch_valid(recording_id, gen):
                self._score_cache.delete_run_cache(recording_id, run_id)
                self._repo.fail_run(run_id, type(exc).__name__, str(exc))
        finally:
            with self._lock:
                self._cancel_events.pop(run_id, None)
                self._run_recordings.pop(run_id, None)

    def get_run(self, recording_id: str, run_id: str) -> SpikeNet2RunResponse:
        row = self._repo.get_run(recording_id, run_id)
        if row is None:
            raise SpikeNet2DomainError("SPIKENET2_RUN_NOT_FOUND", "未找到对应的 SpikeNet2 扫描任务。", 404)
        return SpikeNet2RunResponse.model_validate({**row, "execution_snapshot": build_spikenet2_execution_snapshot(row)})

    def list_runs(self, recording_id: str) -> list[SpikeNet2RunResponse]:
        return [SpikeNet2RunResponse.model_validate({**r, "execution_snapshot": build_spikenet2_execution_snapshot(r)}) for r in self._repo.list_runs(recording_id)]

    def cancel_run(self, recording_id: str, run_id: str) -> SpikeNet2RunResponse:
        with self._lock:
            ev = self._cancel_events.get(run_id)
            if ev is not None and self._run_recordings.get(run_id) == recording_id:
                ev.set()
            row = self._repo.cancel_run(recording_id, run_id)
        if row is None:
            raise SpikeNet2DomainError("SPIKENET2_RUN_NOT_FOUND", "未找到对应的 SpikeNet2 扫描任务。", 404)
        return SpikeNet2RunResponse.model_validate({**row, "execution_snapshot": build_spikenet2_execution_snapshot(row)})

    def get_window_scores(self, recording_id: str, run_id: str, *, start_s: float | None = None, end_s: float | None = None, offset: int = 0, limit: int = 500) -> list[SpikeNet2WindowScoreDto]:
        if self.get_run(recording_id, run_id).status != "completed":
            raise SpikeNet2DomainError("SPIKENET2_RUN_NOT_COMPLETED", "仅已完成的扫描可读取窗口评分。", 409)
        return build_window_scores_page(self._score_cache, recording_id, run_id, error_cls=SpikeNet2DomainError, start_s=start_s, end_s=end_s, offset=offset, limit=limit)

    def create_candidate_version(self, recording_id: str, run_id: str, req: SpikeNet2CreateCandidateVersionRequest) -> SpikeNet2CandidateVersionDto:
        if self.get_run(recording_id, run_id).status != "completed":
            raise SpikeNet2DomainError("SPIKENET2_RUN_NOT_COMPLETED", "只有已完成的扫描任务才能生成候选版本。", 409)
        return rebuild_candidate_version(self._repo, self._score_cache, recording_id, run_id, req, error_cls=SpikeNet2DomainError)

    def get_candidates_page(self, recording_id: str, run_id: str, *, version_id: str | None = None, display_min_score: float | None = None, review_status: str | None = None, page: int = 1, page_size: int = 50) -> SpikeNet2CandidatePageResponse:
        self.get_run(recording_id, run_id)
        return query_candidates_page_dto(self._repo, recording_id, run_id, error_cls=SpikeNet2DomainError, version_id=version_id, display_min_score=display_min_score, review_status=review_status, page=page, page_size=page_size)

    def patch_review(self, recording_id: str, event_id: str, req: SpikeNet2ReviewPatchRequest) -> SpikeNet2ReviewRevisionDto:
        return apply_review_patch(self._repo, recording_id, event_id, req, error_cls=SpikeNet2DomainError)

    def write_candidate_to_event_marker(self, recording_id: str, event_id: str) -> dict[str, Any]:
        return write_event_marker(self._repo, self._event_markers, recording_id, event_id, error_cls=SpikeNet2DomainError)

    def export_version(self, recording_id: str, run_id: str, *, version_id: str | None = None, display_min_score: float | None = None, include_free_notes: bool = False, fmt: str = "json") -> SpikeNet2ExportResponse | str:
        return export_candidate_version_payload(self._repo, recording_id, run_id, error_cls=SpikeNet2DomainError, version_id=version_id, display_min_score=display_min_score, include_free_notes=include_free_notes, fmt=fmt)

    def invalidate_recording(self, recording_id: str) -> None:
        with self._lock:
            self._generations[recording_id] = self._generations.get(recording_id, 0) + 1
            for run_id, rec_id in list(self._run_recordings.items()):
                if rec_id == recording_id and (ev := self._cancel_events.get(run_id)) is not None:
                    ev.set()
        self._score_cache.delete_recording(recording_id)
        self._repo.delete_recording_data(recording_id)

    def clear_caches(self) -> None:
        with self._lock:
            self._score_cache.clear_all()
            reset_spikenet2_runtime_cache()

    def cache_stats(self) -> tuple[int, int]:
        return self._score_cache.inspect_cache()

    def shutdown(self, wait: bool = True) -> None:
        with self._lock:
            self._closed = True
            for ev in self._cancel_events.values():
                ev.set()
        self._executor.shutdown(wait=wait)
        reset_spikenet2_runtime_cache()

    def sleep_summary(self, recording_id, run_id, version_id, request):
        from app.services.analysis.spikenet2_review_ops import sleep_summary
        return sleep_summary(self._repo, self._score_cache, recording_id, run_id, version_id,
                             request, SpikeNet2DomainError)
