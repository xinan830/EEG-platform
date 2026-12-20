"""FastAPI routes for versioned research batch recipes & scientific reports (G5)."""

from __future__ import annotations

from fastapi import APIRouter, Request, status

from app.core.api_contract import error_response
from app.models.research_batch import ResearchBatchCreateRequest, ResearchBatchSummaryResponse

router = APIRouter(prefix="/api/batch-runs/research", tags=["research-batch"])


@router.post("", response_model=ResearchBatchSummaryResponse, status_code=status.HTTP_201_CREATED)
def create_research_batch(payload: ResearchBatchCreateRequest, request: Request) -> ResearchBatchSummaryResponse:
    return request.app.state.research_batch_service.create_and_run(payload)


@router.get("/{batch_id}", response_model=ResearchBatchSummaryResponse)
def get_research_batch(batch_id: str, request: Request) -> ResearchBatchSummaryResponse:
    try:
        return request.app.state.research_batch_service.get_summary(batch_id)
    except KeyError:
        return error_response(request, 404, "RESEARCH_BATCH_NOT_FOUND", "科研批处理任务不存在")  # type: ignore[return-value]


@router.post("/{batch_id}/cancel", response_model=ResearchBatchSummaryResponse)
def cancel_research_batch(batch_id: str, request: Request) -> ResearchBatchSummaryResponse:
    try:
        return request.app.state.research_batch_service.cancel_batch(batch_id)
    except KeyError:
        return error_response(request, 404, "RESEARCH_BATCH_NOT_FOUND", "科研批处理任务不存在")  # type: ignore[return-value]


@router.post("/{batch_id}/retry", response_model=ResearchBatchSummaryResponse)
def retry_research_batch(batch_id: str, request: Request) -> ResearchBatchSummaryResponse:
    try:
        return request.app.state.research_batch_service.retry_failed(batch_id)
    except KeyError:
        return error_response(request, 404, "RESEARCH_BATCH_NOT_FOUND", "科研批处理任务不存在")  # type: ignore[return-value]
