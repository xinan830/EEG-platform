"""Thin HTTP router for unified recording input-state, session confirmation, and display preferences."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from app.core.api_contract import error_response
from app.services.recordings.recording_input_state import (
    confirm_shared_reference,
    assemble_input_state,
    revoke_shared_reference,
    save_recording_presentation,
    validate_recording_derived_montage,
)
from app.services.recordings.shared_reference_sessions import SharedReferenceError

router = APIRouter(prefix="/api/recordings", tags=["recording-input-selection"])


class SharedReferenceConfirmRequest(BaseModel):
    model_config = {"extra": "forbid"}

    expected_source_sha256: str | None = None
    expected_role_fingerprint: str | None = None
    expected_selection_revision: int | None = None


class ChannelPresentationItem(BaseModel):
    model_config = {"extra": "forbid"}

    source_column: int = Field(ge=0)
    show_in_review: bool | None = None
    display_order: int | None = Field(default=None, ge=0)
    color: str | None = None


class ChannelPresentationUpdateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    channels: list[ChannelPresentationItem]


class DerivedFormulaItem(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(min_length=1)
    positive: str = Field(min_length=1)
    negative_kind: str = "originalhardwarereference"
    negative_labels: list[str] = Field(default_factory=list)
    negative_weights: list[float] = Field(default_factory=list)


class DerivedMontageValidateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    formulas: list[DerivedFormulaItem] = Field(min_length=1)
    bad_channels: list[str] = Field(default_factory=list)
    confirmation_id: str | None = None


def _service(request: Request):
    return request.app.state.recording_service


@router.get("/{recording_id}/input-state")
def read_input_state(recording_id: str, request: Request):
    try:
        service = _service(request)
        return assemble_input_state(service, service.require_recording(recording_id), preview=True)
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "RECORDING_INPUT_STATE_INVALID", str(exc))


@router.post("/{recording_id}/shared-reference/confirm")
def confirm_reference(recording_id: str, payload: SharedReferenceConfirmRequest, request: Request):
    try:
        return confirm_shared_reference(
            _service(request),
            recording_id,
            expected_source_sha256=payload.expected_source_sha256,
            expected_role_fingerprint=payload.expected_role_fingerprint,
            expected_selection_revision=payload.expected_selection_revision,
        )
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SharedReferenceError as exc:
        return error_response(request, exc.status_code, exc.code, exc.message, exc.details)


@router.delete("/{recording_id}/shared-reference/confirm")
def revoke_reference(
    recording_id: str,
    request: Request,
    confirmation_id: str = Query(min_length=1),
):
    try:
        return revoke_shared_reference(_service(request), recording_id, confirmation_id=confirmation_id)
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SharedReferenceError as exc:
        return error_response(request, exc.status_code, exc.code, exc.message, exc.details)


@router.put("/{recording_id}/channel-presentation")
def update_channel_presentation(recording_id: str, payload: ChannelPresentationUpdateRequest, request: Request):
    try:
        return save_recording_presentation(
            _service(request),
            recording_id,
            [item.model_dump(exclude_none=True) for item in payload.channels],
        )
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "CHANNEL_PRESENTATION_INVALID", str(exc))


@router.post("/{recording_id}/derived-montage/validate")
def validate_derived_montage(recording_id: str, payload: DerivedMontageValidateRequest, request: Request):
    try:
        return validate_recording_derived_montage(
            _service(request),
            recording_id,
            [item.model_dump() for item in payload.formulas],
            bad_channels=payload.bad_channels,
            confirmation_id=payload.confirmation_id,
        )
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SharedReferenceError as exc:
        return error_response(request, exc.status_code, exc.code, exc.message, exc.details)
    except ValueError as exc:
        text = str(exc)
        code = text.split(":", 1)[0] if ":" in text else "DERIVED_MONTAGE_INVALID"
        return error_response(request, 422, code, text)
