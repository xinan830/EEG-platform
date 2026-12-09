"""Read-only analysis result and reproducible export resources."""

from typing import Literal

import pydantic_core
from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from app.core.api_contract import error_response
from app.models.result_preview import StructuredPreviewPage
from app.models.iapf_fit import IapfFitResponse
from app.services.analysis.results.iapf_fit import IapfFitParameterError, read_iapf_fit
from app.services.analysis.runs.artifacts import ArtifactIntegrityError, WindowIndexUnavailable
from app.services.analysis.results.results import ResultExportUnavailable


router = APIRouter(prefix="/api/runs", tags=["results"])


@router.get("/{run_id}/iapf-fit", response_model=IapfFitResponse)
def iapf_fit(run_id: str, request: Request, cursor_s: float | None = Query(default=None, ge=0, allow_inf_nan=False)):
    try:
        return read_iapf_fit(request.app.state.result_service, run_id, cursor_s=cursor_s)
    except KeyError:
        return error_response(request, 404, "RUN_NOT_FOUND", "分析运行不存在")
    except ArtifactIntegrityError:
        return error_response(request, 409, "ARTIFACT_INTEGRITY_FAILED", "IAPF 诊断产物校验失败")
    except IapfFitParameterError as exc:
        return error_response(request, 422, "IAPF_FIT_PARAMETER_INVALID", str(exc))
    except (IndexError, ValueError, WindowIndexUnavailable) as exc:
        return error_response(request, 409, "IAPF_FIT_UNAVAILABLE", str(exc))


@router.get("/{run_id}/result")
def get_result(run_id: str, request: Request):
    try:
        return request.app.state.result_service.view(run_id)
    except KeyError:
        return error_response(request, 404, "RUN_NOT_FOUND", "分析运行不存在")


@router.get("/{run_id}/structured-preview")
def structured_preview(run_id: str, request: Request, max_cells: int = Query(default=100_000, ge=1, le=1_000_000)):
    try:
        return request.app.state.result_service.structured_preview(run_id, max_cells=max_cells)
    except KeyError:
        return error_response(request, 404, "RUN_NOT_FOUND", "分析运行不存在")
    except ArtifactIntegrityError:
        return error_response(request, 409, "ARTIFACT_INTEGRITY_FAILED", "结果文件校验失败")
    except ValueError as exc:
        return error_response(request, 409, "STRUCTURED_PREVIEW_UNAVAILABLE", str(exc))


@router.get("/{run_id}/structured-preview-page", response_model=StructuredPreviewPage)
def structured_preview_page(
    run_id: str, request: Request,
    start_window: int = Query(default=0, ge=0),
    max_cells: int = Query(default=100_000, ge=1, le=1_000_000),
    evidence_mode: Literal["full", "compact", "none"] = Query(default="full"),
    array_keys: str | None = Query(default=None),
):
    parsed_keys = [item.strip() for item in array_keys.split(",") if item.strip()] if array_keys is not None else None
    try:
        payload = request.app.state.result_service.structured_preview_page(
            run_id,
            start_window=start_window,
            max_cells=max_cells,
            evidence_mode=evidence_mode,
            array_keys=parsed_keys,
        )
        return Response(content=pydantic_core.to_json(payload), media_type="application/json")
    except KeyError:
        return error_response(request, 404, "RUN_NOT_FOUND", "分析运行不存在")
    except ArtifactIntegrityError:
        return error_response(request, 409, "ARTIFACT_INTEGRITY_FAILED", "结果窗口文件校验失败")
    except WindowIndexUnavailable as exc:
        return error_response(request, 409, "RESULT_WINDOW_INDEX_UNAVAILABLE", str(exc))
    except (IndexError, ValueError) as exc:
        return error_response(request, 409, "STRUCTURED_PREVIEW_UNAVAILABLE", str(exc))


@router.get("/{run_id}/window-preview")
def window_preview(
    run_id: str,
    request: Request,
    cursor_sample: int | None = Query(default=None, ge=0),
    cursor_s: float | None = Query(default=None, ge=0),
):
    try:
        return request.app.state.result_service.window_preview(
            run_id, cursor_sample=cursor_sample, cursor_s=cursor_s,
        )
    except KeyError:
        return error_response(request, 404, "RUN_NOT_FOUND", "分析运行不存在")
    except ArtifactIntegrityError:
        return error_response(request, 409, "ARTIFACT_INTEGRITY_FAILED", "结果窗口文件校验失败")
    except WindowIndexUnavailable as exc:
        return error_response(request, 409, "RESULT_WINDOW_INDEX_UNAVAILABLE", str(exc))
    except (IndexError, ValueError) as exc:
        return error_response(request, 409, "RESULT_WINDOW_UNAVAILABLE", str(exc))


@router.get("/{run_id}/psd-summary")
def psd_summary(run_id: str, request: Request):
    try:
        return request.app.state.result_service.psd_summary(run_id)
    except KeyError:
        return error_response(request, 404, "RUN_NOT_FOUND", "分析运行不存在")
    except ArtifactIntegrityError:
        return error_response(request, 409, "ARTIFACT_INTEGRITY_FAILED", "结果文件校验失败")
    except ValueError as exc:
        return error_response(request, 409, "PSD_SUMMARY_UNAVAILABLE", str(exc))


@router.get("/{run_id}/export")
def export_result(run_id: str, request: Request, validation_id: str | None = Query(default=None)):
    try:
        package = request.app.state.result_service.export(run_id, validation_id)
    except KeyError:
        return error_response(request, 404, "RESULT_OR_VALIDATION_NOT_FOUND", "结果或校验记录不存在")
    except ArtifactIntegrityError:
        return error_response(request, 409, "ARTIFACT_INTEGRITY_FAILED", "结果文件校验失败")
    except ResultExportUnavailable as exc:
        return error_response(request, 409, "RESULT_EXPORT_UNAVAILABLE", str(exc))
    return Response(package, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="run-{run_id}-export.zip"'})
