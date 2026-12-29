"""Candidate versioning, review mutations, event markers, and export operations for SpikeNet2."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from app.models.spikenet2_ied import (
    SpikeNet2CandidateEventDto,
    SpikeNet2CandidatePageResponse,
    SpikeNet2CandidateVersionDto,
    SpikeNet2CreateCandidateVersionRequest,
    SpikeNet2CreateRunRequest,
    SpikeNet2ExportResponse,
    SpikeNet2ReviewPatchRequest,
    SpikeNet2ReviewRevisionDto,
    SpikeNet2SuppressedChannelDto,
    SpikeNet2WindowScoreDto,
)
from app.scientific.contracts.spikenet2_ied import SPIKENET2_COMBINED_37_CHANNELS
from app.services.analysis.spikenet2_export import (
    build_spikenet2_export_response,
    render_spikenet2_export_csv,
)
from app.services.analysis.spikenet2_scan_runner import build_candidate_events_payload


def _decode_suppressed_channels(low_mask: int, high_mask: int) -> list[SpikeNet2SuppressedChannelDto]:
    if not low_mask and not high_mask:
        return []
    items: list[SpikeNet2SuppressedChannelDto] = []
    for idx, ch_name in enumerate(SPIKENET2_COMBINED_37_CHANNELS):
        bit = 1 << idx
        if high_mask & bit:
            items.append(SpikeNet2SuppressedChannelDto(channel=ch_name, reason="above_max_uv"))
        elif low_mask & bit:
            items.append(SpikeNet2SuppressedChannelDto(channel=ch_name, reason="below_min_uv"))
    return items


def build_window_scores_page(
    score_cache: Any,
    recording_id: str,
    run_id: str,
    *,
    error_cls: type[Exception],
    start_s: float | None = None,
    end_s: float | None = None,
    offset: int = 0,
    limit: int = 500,
) -> list[SpikeNet2WindowScoreDto]:
    paged = start_s is None and end_s is None
    scores = score_cache.read_scores(recording_id, run_id, offset=offset if paged else 0,
                                     limit=limit if paged else None)
    if scores is None:
        raise error_cls("SPIKENET2_SCORE_CACHE_MISSING", "原始逐窗分数缓存已清理，请重新扫描。", 404)
    if start_s is not None:
        scores = [w for w in scores if w.end_s > start_s]
    if end_s is not None:
        scores = [w for w in scores if w.start_s < end_s]
    sliced = scores if paged else scores[max(0, offset):max(0, offset) + max(1, min(limit, 5000))]
    return [
        SpikeNet2WindowScoreDto(
            window_index=w.window_index, start_s=w.start_s, end_s=w.end_s,
            raw_start_sample=w.raw_start_sample, raw_end_sample=w.raw_end_sample,
            score=w.score, is_valid=w.is_valid, invalid_reason=w.invalid_reason,
            suppressed_channel_count=w.suppressed_channel_count,
            suppressed_channels=_decode_suppressed_channels(w.suppressed_low_mask, w.suppressed_high_mask),
        )
        for w in sliced
    ]


def reuse_scored_run(repo, score_cache, recording_id, inference_key, req: SpikeNet2CreateRunRequest, error_cls):
    run = repo.find_reusable_run(recording_id, inference_key)
    if not run or run["status"] in {"queued", "running"}:
        return run
    run_id = run["run_id"]
    if run["status"] != "completed" or not score_cache.has_cache(recording_id, run_id):
        return None
    # Older clients omit the rule and must not replace a reviewed candidate version.
    if "split_peaks" in req.model_fields_set:
        version = repo.get_candidate_version(recording_id, run_id)
        if version and (version["rules_version"] == "spikenet2-peaks-v1") != req.split_peaks:
            rules = SpikeNet2CreateCandidateVersionRequest(
                generation_threshold=version["generation_threshold"], merge_gap_s=version["merge_gap_s"],
                max_suppressed_channels=version["max_suppressed_channels"], split_peaks=req.split_peaks,
            )
            rebuild_candidate_version(repo, score_cache, recording_id, run_id, rules, error_cls=error_cls)
    return run


def rebuild_candidate_version(
    repo: Any,
    score_cache: Any,
    recording_id: str,
    run_id: str,
    req: SpikeNet2CreateCandidateVersionRequest,
    *,
    error_cls: type[Exception],
) -> SpikeNet2CandidateVersionDto:
    scores = score_cache.read_scores(recording_id, run_id)
    if scores is None:
        raise error_cls("SPIKENET2_SCORE_CACHE_MISSING", "原始逐窗分数缓存不可用，请重新扫描。", 409)
    events, cov_s, cov_min, rules_ver = build_candidate_events_payload(
        scores, generation_threshold=req.generation_threshold,
        split_peaks=req.split_peaks,
        merge_gap_s=req.merge_gap_s, max_suppressed_channels=req.max_suppressed_channels,
    )
    ver = repo.create_candidate_version_with_events(
        version_id=f"ver_{uuid4().hex[:16]}", run_id=run_id, recording_id=recording_id,
        rules_version=rules_ver, generation_threshold=req.generation_threshold,
        merge_gap_s=req.merge_gap_s, max_suppressed_channels=req.max_suppressed_channels,
        valid_coverage_s=cov_s, valid_coverage_min=cov_min, events=events,
    )
    return SpikeNet2CandidateVersionDto.model_validate(ver)


def query_candidates_page_dto(
    repo: Any,
    recording_id: str,
    run_id: str,
    *,
    error_cls: type[Exception],
    version_id: str | None = None,
    display_min_score: float | None = None,
    review_status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> SpikeNet2CandidatePageResponse:
    version = repo.get_candidate_version(recording_id, run_id, version_id)
    if version is None:
        raise error_cls("SPIKENET2_VERSION_NOT_FOUND", "未找到对应的候选版本。", 404)
    total, filtered, items = repo.query_candidates_page(
        recording_id, run_id, version["version_id"],
        display_min_score=display_min_score, review_status=review_status,
        page=page, page_size=page_size,
    )
    return SpikeNet2CandidatePageResponse(
        version=SpikeNet2CandidateVersionDto.model_validate(version),
        display_min_score=display_min_score,
        total_candidates=total,
        filtered_count=filtered,
        page=max(1, page),
        page_size=max(1, page_size),
        items=[SpikeNet2CandidateEventDto.model_validate(it) for it in items],
    )


def apply_review_patch(
    repo: Any,
    recording_id: str,
    event_id: str,
    req: SpikeNet2ReviewPatchRequest,
    *,
    error_cls: type[Exception],
) -> SpikeNet2ReviewRevisionDto:
    outcome, _, rev = repo.patch_review(
        recording_id, event_id, expected_revision=req.expected_revision,
        status=req.status, note=req.note,
    )
    if outcome == "not_found":
        raise error_cls("SPIKENET2_EVENT_NOT_FOUND", "未找到对应的候选事件。", 404)
    if outcome == "conflict":
        raise error_cls("SPIKENET2_REVIEW_CONFLICT", "审核修订号已过期，请刷新后重试。", 409)
    return SpikeNet2ReviewRevisionDto.model_validate(rev)


def write_event_marker(
    repo: Any,
    event_markers: Any,
    recording_id: str,
    event_id: str,
    *,
    error_cls: type[Exception],
) -> dict[str, Any]:
    if event_markers is None:
        raise error_cls("EVENT_MARKERS_UNAVAILABLE", "事件标注服务不可用。", 503)
    event = repo.get_candidate(recording_id, event_id)
    if event is None:
        raise error_cls("SPIKENET2_EVENT_NOT_FOUND", "未找到对应的候选事件。", 404)
    time_s = float(event["representative_time_s"])
    label = f"SpikeNet2 IED ({event['review_status']})"
    for marker in event_markers.list_markers(recording_id):
        if abs(float(marker["time_s"]) - time_s) <= 1e-4 and str(marker["label"]) == label:
            return {"deduplicated": True, "marker_id": marker["id"], "time_s": marker["time_s"], "label": marker["label"]}
    created = event_markers.create(
        recording_id, time_s=time_s, label=label, duration_s=0.0,
    )
    return {"deduplicated": False, "marker_id": created["id"], "time_s": created["time_s"], "label": created["label"]}


def export_candidate_version_payload(
    repo: Any,
    recording_id: str,
    run_id: str,
    *,
    error_cls: type[Exception],
    version_id: str | None = None,
    display_min_score: float | None = None,
    include_free_notes: bool = False,
    fmt: str = "json",
) -> SpikeNet2ExportResponse | str:
    run = repo.get_run(recording_id, run_id)
    if run is None:
        raise error_cls("SPIKENET2_RUN_NOT_FOUND", "未找到对应的 SpikeNet2 扫描任务。", 404)
    version = repo.get_candidate_version(recording_id, run_id, version_id)
    if version is None:
        raise error_cls("SPIKENET2_VERSION_NOT_FOUND", "未找到对应的候选版本。", 404)
    total, filtered, items = repo.list_all_candidates_for_export(
        recording_id, run_id, version["version_id"], display_min_score=display_min_score,
    )
    payload = build_spikenet2_export_response(
        run=run, version=version, events=items,
        total_candidates=total, filtered_count=filtered,
        display_min_score=display_min_score, include_free_notes=include_free_notes,
    )
    return render_spikenet2_export_csv(payload) if fmt == "csv" else payload


def sleep_summary(repo, score_cache, recording_id, run_id, version_id, request, error_cls):
    from app.scientific.primitives import sleep_distribution
    from app.models.spikenet2_ied import IedStageSummary

    version = repo.get_candidate_version(recording_id, run_id, version_id)
    if request.recording_id != recording_id or version is None:
        raise error_cls("SPIKENET2_VERSION_NOT_FOUND", "录音或候选版本不匹配", 409)
    scores = score_cache.read_scores(recording_id, run_id)
    if scores is None:
        raise error_cls("SPIKENET2_SCORE_CACHE_MISSING", "缺少原始有效窗，不能计算分期密度", 409)
    _, _, events = repo.list_all_candidates_for_export(recording_id, run_id, version_id)
    return [IedStageSummary(**row) for row in sleep_distribution(
        scores, version["max_suppressed_channels"], events, request.epochs)]
