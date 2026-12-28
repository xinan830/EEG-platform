"""Thin HTTP transport adapter for offline SpikeNet2 IED candidate screening and review."""

from __future__ import annotations

from typing import Literal, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import PlainTextResponse

from app.models.spikenet2_ied import (
    IedSleepRequest, IedStageSummary,
    SpikeNet2CandidatePageResponse,
    SpikeNet2CandidateVersionDto,
    SpikeNet2CreateCandidateVersionRequest,
    SpikeNet2CreateRunRequest,
    SpikeNet2EligibilityResponse,
    SpikeNet2ExportResponse,
    SpikeNet2ReviewPatchRequest,
    SpikeNet2ReviewRevisionDto,
    SpikeNet2ReviewStatus,
    SpikeNet2RunResponse,
    SpikeNet2WindowScoreDto,
)

router = APIRouter(prefix="/api/recordings/{recording_id}/ied", tags=["spikenet2-ied"])


def _service(request: Request):
    return request.app.state.spikenet2_ied_service


@router.get("/eligibility", response_model=SpikeNet2EligibilityResponse)
def get_eligibility(
    recording_id: str,
    request: Request,
    run_self_test: bool = Query(default=True),
) -> SpikeNet2EligibilityResponse:
    return _service(request).check_eligibility(recording_id, run_model_self_test=run_self_test)


@router.get("/runs", response_model=list[SpikeNet2RunResponse])
def list_runs(recording_id: str, request: Request) -> list[SpikeNet2RunResponse]:
    return _service(request).list_runs(recording_id)


@router.post("/runs", response_model=SpikeNet2RunResponse, status_code=202)
def create_run(
    recording_id: str,
    body: SpikeNet2CreateRunRequest,
    request: Request,
) -> SpikeNet2RunResponse:
    return _service(request).start_run(recording_id, body)


@router.get("/runs/{run_id}", response_model=SpikeNet2RunResponse)
def get_run(recording_id: str, run_id: str, request: Request) -> SpikeNet2RunResponse:
    return _service(request).get_run(recording_id, run_id)


@router.post("/runs/{run_id}/cancel", response_model=SpikeNet2RunResponse)
def cancel_run(recording_id: str, run_id: str, request: Request) -> SpikeNet2RunResponse:
    return _service(request).cancel_run(recording_id, run_id)


@router.get("/runs/{run_id}/scores", response_model=list[SpikeNet2WindowScoreDto])
def get_window_scores(
    recording_id: str,
    run_id: str,
    request: Request,
    start_s: Optional[float] = Query(default=None, ge=0.0),
    end_s: Optional[float] = Query(default=None, gt=0.0),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=500, ge=1, le=5000),
) -> list[SpikeNet2WindowScoreDto]:
    return _service(request).get_window_scores(
        recording_id, run_id, start_s=start_s, end_s=end_s, offset=offset, limit=limit,
    )


@router.post("/runs/{run_id}/candidates", response_model=SpikeNet2CandidateVersionDto)
def create_candidate_version(
    recording_id: str,
    run_id: str,
    body: SpikeNet2CreateCandidateVersionRequest,
    request: Request,
) -> SpikeNet2CandidateVersionDto:
    return _service(request).create_candidate_version(recording_id, run_id, body)


@router.get("/runs/{run_id}/candidates", response_model=SpikeNet2CandidatePageResponse)
def get_candidates_page(
    recording_id: str,
    run_id: str,
    request: Request,
    version_id: Optional[str] = Query(default=None),
    display_min_score: Optional[float] = Query(default=None, ge=0.0, le=1.0),
    review_status: Optional[SpikeNet2ReviewStatus] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=500),
) -> SpikeNet2CandidatePageResponse:
    return _service(request).get_candidates_page(
        recording_id, run_id, version_id=version_id,
        display_min_score=display_min_score, review_status=review_status,
        page=page, page_size=page_size,
    )


@router.patch("/candidates/{event_id}/review", response_model=SpikeNet2ReviewRevisionDto)
def patch_candidate_review(
    recording_id: str,
    event_id: str,
    body: SpikeNet2ReviewPatchRequest,
    request: Request,
) -> SpikeNet2ReviewRevisionDto:
    return _service(request).patch_review(recording_id, event_id, body)


@router.post("/candidates/{event_id}/marker")
def write_candidate_marker(
    recording_id: str,
    event_id: str,
    request: Request,
) -> dict[str, object]:
    return _service(request).write_candidate_to_event_marker(recording_id, event_id)


@router.get("/runs/{run_id}/export", response_model=None)
def export_candidate_version(
    recording_id: str,
    run_id: str,
    request: Request,
    version_id: Optional[str] = Query(default=None),
    format: Literal["json", "csv"] = Query(default="json"),
    display_min_score: Optional[float] = Query(default=None, ge=0.0, le=1.0),
    include_free_notes: bool = Query(default=False),
) -> SpikeNet2ExportResponse | PlainTextResponse:
    result = _service(request).export_version(
        recording_id, run_id, version_id=version_id,
        display_min_score=display_min_score,
        include_free_notes=include_free_notes, fmt=format,
    )
    if format == "csv":
        return PlainTextResponse(
            content=str(result),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="spikenet2_{run_id}.csv"'},
        )
    return result  # type: ignore[return-value]


@router.post("/runs/{run_id}/versions/{version_id}/sleep", response_model=list[IedStageSummary])
def sleep_summary(recording_id: str, run_id: str, version_id: str, body: IedSleepRequest,
                  request: Request) -> list[IedStageSummary]:
    return _service(request).sleep_summary(recording_id, run_id, version_id, body)
