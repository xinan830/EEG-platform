"""HTTP routes for per-project recording trash (list, trash, restore, purge, empty)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.core.api_contract import error_response
from app.models.research_project import (
    ProjectRecordingDeletionResponse,
    ProjectTrashEmptyResponse,
    Session,
)
from app.services.workspace.projects import ProjectService

router = APIRouter(tags=["projects"])


def _service(request: Request) -> ProjectService:
    return request.app.state.project_service


@router.get("/{project_id}/trash/sessions", response_model=list[Session])
def list_trashed_sessions(project_id: str, request: Request):
    try:
        return _service(request).list_trashed_sessions(project_id)
    except KeyError:
        return error_response(request, 404, "PROJECT_NOT_FOUND", "项目不存在")


@router.post("/{project_id}/sessions/{session_id}/trash", response_model=Session)
def trash_project_recording(project_id: str, session_id: str, request: Request):
    try:
        session = _service(request).trash_imported_recording(project_id, session_id)
    except KeyError:
        return error_response(request, 404, "RECORDING_SESSION_NOT_FOUND", "项目中的导入记录不存在")
    except ValueError as exc:
        return error_response(request, 422, "RECORDING_TRASH_UNSUPPORTED", str(exc))
    request.app.state.audit_service.record(
        "recording.trash_project", str(getattr(request.state, "request_id", "unknown")),
        recording_id=session.recording_id, session_id=session_id,
        parameters={"project_id": project_id},
    )
    return session


@router.post("/{project_id}/trash/sessions/{session_id}/restore", response_model=Session)
def restore_trashed_recording(project_id: str, session_id: str, request: Request):
    try:
        session = _service(request).restore_trashed_recording(project_id, session_id)
    except KeyError:
        return error_response(request, 404, "TRASHED_SESSION_NOT_FOUND", "回收站中未找到该记录")
    request.app.state.audit_service.record(
        "recording.restore_project", str(getattr(request.state, "request_id", "unknown")),
        recording_id=session.recording_id, session_id=session_id,
        parameters={"project_id": project_id},
    )
    return session


@router.delete("/{project_id}/trash/sessions/{session_id}", response_model=ProjectRecordingDeletionResponse)
def purge_trashed_recording(project_id: str, session_id: str, request: Request):
    try:
        recording_id = _service(request).purge_trashed_recording(project_id, session_id)
        recording_deleted = request.app.state.recording_service.delete_import_if_unreferenced(recording_id)
    except KeyError:
        return error_response(request, 404, "TRASHED_SESSION_NOT_FOUND", "回收站中未找到该记录")
    except ValueError as exc:
        return error_response(request, 422, "RECORDING_DELETE_UNSUPPORTED", str(exc))
    request.app.state.audit_service.record(
        "recording.purge_project_trash", str(getattr(request.state, "request_id", "unknown")),
        recording_id=recording_id, session_id=session_id,
        parameters={"project_id": project_id, "recording_deleted": recording_deleted},
    )
    return ProjectRecordingDeletionResponse(
        session_id=session_id, recording_id=recording_id, recording_deleted=recording_deleted,
    )


@router.post("/{project_id}/trash/empty", response_model=ProjectTrashEmptyResponse)
def empty_project_trash(project_id: str, request: Request):
    try:
        recording_ids = _service(request).empty_project_trash(project_id)
    except KeyError:
        return error_response(request, 404, "PROJECT_NOT_FOUND", "项目不存在")
    deleted_recordings = 0
    for recording_id in set(recording_ids):
        if request.app.state.recording_service.delete_import_if_unreferenced(recording_id):
            deleted_recordings += 1
    request.app.state.audit_service.record(
        "recording.empty_project_trash", str(getattr(request.state, "request_id", "unknown")),
        parameters={
            "project_id": project_id,
            "deleted_sessions": len(recording_ids),
            "deleted_recordings": deleted_recordings,
        },
    )
    return ProjectTrashEmptyResponse(
        deleted_sessions=len(recording_ids),
        deleted_recordings=deleted_recordings,
    )
