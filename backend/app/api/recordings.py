from dataclasses import fields
import json
from typing import Optional

from fastapi import APIRouter, File, Form, Query, Request, UploadFile, status
from pydantic import TypeAdapter, ValidationError

from app.models.recording import RawSampleRangeResponse, RecordingSummary
from app.models.wpf_recording import WpfRecordingRegistrationRequest
from app.models.analysis_config import AnalysisConfigRequest
from app.models.montage import CustomMontageChannelPayload
from app.models.spectral_validation import SpectralReferenceValidationRequest
from app.services.analysis.runs.independent_spectral_reference import SpectralReferenceUnavailable
from app.core.api_contract import error_response
from app.services.recordings.recordings import RecordingService
from app.services.recordings.recording_import import EdfBdfImportService, RecordingImportError
from app.services.recordings.recording_access import RecordingAccessError
from app.services.recordings.recording_samples import finite_values_or_none
from app.api.recording_uploads import publish_upload, stage_upload
from app.api.recording_import_channels import router as import_channels_router
from app.api.vepiset_import import router as vepiset_router
from app.services.analysis.spectral_analysis import SpectralAnalysisService
from app.services.viewer.montage import build_montage, describe_montages, montage_formulas
from app.services.viewer.recording_waveform import RecordingWaveformService


router = APIRouter(prefix="/api/recordings", tags=["recordings"])
router.include_router(vepiset_router)
router.include_router(import_channels_router)
MAX_RAW_SAMPLE_CELLS = 500_000


def _custom_montage(value: str | None) -> list[dict[str, object]] | None:
    if value is None:
        return None
    try:
        payload = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError("自定义 Montage 定义不是有效 JSON") from exc
    try:
        rows = TypeAdapter(list[CustomMontageChannelPayload]).validate_python(payload)
    except ValidationError as exc:
        raise ValueError("自定义 Montage 定义格式不正确") from exc
    return [row.model_dump() for row in rows]


def _serialize(recording: RecordingSummary) -> dict:
    data = {field.name: getattr(recording, field.name) for field in fields(RecordingSummary)}
    data["channels"] = list(recording.channels)
    if any(m.get("id", "").startswith("input-") and m.get("reference_basis") != "import_user_declaration"
           for m in recording.montage_catalogue):
        from app.services.recordings.imported_analysis_signals import imported_montage_catalogue
        data["montage_catalogue"] = list(imported_montage_catalogue(recording))
    else:
        data["montage_catalogue"] = list(recording.montage_catalogue)
    return data


def _service(request: Request) -> RecordingService:
    return request.app.state.recording_service


def _waveform(request: Request) -> RecordingWaveformService:
    return request.app.state.recording_waveform_service


def _spectral(request: Request) -> SpectralAnalysisService:
    return request.app.state.spectral_analysis_service


def _spectral_reference_service(request: Request):
    return request.app.state.independent_spectral_reference_service


def _record_audit(request: Request, action: str, recording_id: str, parameters: dict[str, object]) -> None:
    request.app.state.audit_service.record(
        action, str(getattr(request.state, "request_id", "unknown")), recording_id=recording_id, parameters=parameters,
    )


@router.post("/import", status_code=status.HTTP_201_CREATED)
async def import_recording(
    request: Request,
    file: UploadFile = File(...),
    channel_configuration_snapshot_json: str | None = Form(None),
    export_channel_identity_json: str | None = Form(None),
    physical_range_overrides_json: str | None = Form(None),
    conversion_provenance_json: str | None = Form(None),
) -> dict:
    staged = None
    try:
        importer = EdfBdfImportService(_service(request))
        staged = await stage_upload(request, file, importer)
        recording = await publish_upload(request, lambda check: importer.publish_standalone(
            staged, check, channel_configuration_snapshot_json, export_channel_identity_json,
            physical_range_overrides_json, conversion_provenance_json,
        ))
    except RecordingImportError as exc:
        return error_response(request, exc.status_code, exc.code, str(exc), exc.details)
    except OSError:
        return error_response(request, 507, "RECORDING_IMPORT_STORAGE_FAILED", "无法暂存录制文件，请检查磁盘空间和权限。")
    finally:
        if staged is not None:
            staged.path.unlink(missing_ok=True)
        await file.close()
    _record_audit(request, "recording.import", recording.id, {"extension": recording.extension, "channel_count": len(recording.channels)})
    return _serialize(recording)


@router.get("")
def list_recordings(request: Request) -> list[dict]:
    return [_serialize(recording) for recording in _service(request).list_recordings()]


@router.post("/register-wpf", status_code=status.HTTP_201_CREATED)
def register_wpf_recording(payload: WpfRecordingRegistrationRequest, request: Request) -> dict:
    try:
        recording = _service(request).register_wpf_recording(
            payload.source_directory, signal_mode=payload.signal_mode,
            analysis_montage_profiles=payload.analysis_montage_profiles,
        )
    except ValueError as exc:
        code = getattr(exc, "code", "WPF_RECORDING_INVALID")
        return error_response(request, 422, code, str(exc))
    _record_audit(request, "recording.register_wpf", recording.id, {"source_sha256": recording.source_sha256})
    return _serialize(recording)


@router.get("/{recording_id}/montages")
def list_montages(recording_id: str, request: Request) -> dict:
    try:
        recording = _service(request).require_recording(recording_id)
        return {"recording_id": recording_id, "montages": describe_montages(list(recording.channels))}
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")


@router.get("/{recording_id}")
def get_recording(recording_id: str, request: Request) -> dict:
    try:
        return _serialize(_service(request).require_recording(recording_id))
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")


@router.get("/{recording_id}/file-annotations")
def get_file_annotations(recording_id: str, request: Request):
    service = _service(request)
    try:
        recording = service.require_recording(recording_id)
        with service.open_access_session(recording, scientific_channels=False) as session:
            rate = session.sampling_rate_hz
            annotations = []
            for event in session.events:
                onset = event["elapsed_s"]
                start = round(onset * rate)
                end = round((onset + event.get("duration_s", 0)) * rate)
                annotations.append({"label": event["label"], "start": start, "duration": end - start})
            return annotations
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except RecordingAccessError as exc:
        return error_response(request, 409, exc.code, str(exc))


@router.get("/{recording_id}/raw-samples", response_model=RawSampleRangeResponse)
def get_raw_samples(
    recording_id: str,
    request: Request,
    start_sample: int = Query(ge=0),
    end_sample: int = Query(gt=0),
) -> RawSampleRangeResponse | dict:
    try:
        recording = _service(request).require_recording(recording_id)
        with _service(request).open_access_session(recording, scientific_channels=False) as session:
            channel_count = len(session.channel_names)
            if (end_sample > session.sample_count or end_sample <= start_sample
                    or (end_sample - start_sample) * channel_count > MAX_RAW_SAMPLE_CELLS):
                return error_response(request, 422, "SAMPLE_RANGE_INVALID", "样本范围无效或超过单次读取上限。")
            block = session.read_samples(start_sample, end_sample)
        values = finite_values_or_none(block.values_v)
        return RawSampleRangeResponse(
            recording_id=recording_id, start_sample=start_sample, end_sample=end_sample,
            sampling_rate_hz=block.sampling_rate_hz, channels=list(block.channel_names),
            channel_units=list(block.channel_units), values_v=values,
            unavailable_intervals=[{
                "start_sample": item.start_sample, "end_sample": item.end_sample,
                "reason": item.reason, "channels": list(item.channels),
            } for item in block.unavailable_intervals],
        )
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except RecordingAccessError as exc:
        return error_response(request, 422 if exc.code.endswith("INVALID") else 409, exc.code, str(exc))


@router.get("/{recording_id}/preview")
def get_preview(
    recording_id: str,
    request: Request,
    start_s: float = Query(0.0, ge=0.0),
    window_s: float = Query(10.0, gt=0.0, le=60.0),
) -> dict:
    try:
        recording = _service(request).require_recording(recording_id)
        return _waveform(request).load_preview(recording, start_s=start_s, window_s=window_s)
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "WAVEFORM_PREVIEW_INVALID", str(exc))


@router.get("/{recording_id}/window")
def get_window(
    recording_id: str,
    request: Request,
    start_s: float = Query(0.0, ge=0.0),
    window_s: float = Query(10.0, gt=0.0, le=60.0),
    low_cut_hz: float = Query(0.5, gt=0.0),
    high_cut_hz: float = Query(70.0, gt=0.0),
    notch_hz: Optional[float] = Query(None),
    baseline_stabilization: bool = Query(False),
    reference: str = Query("original"),
    montage: Optional[str] = Query(None),
    average_exclude: Optional[str] = Query(None),
    custom_montage: Optional[str] = Query(None),
    channels: Optional[str] = Query(None),
) -> dict:
    """阅图模式：拖动时间轴时只读取并返回当前完整窗口。"""
    try:
        recording = _service(request).require_recording(recording_id)
        requested_channels = [item.strip() for item in channels.split(",") if item.strip()] if channels else None
        payload = _waveform(request).load_window(
            recording,
            start_s=start_s,
            window_s=window_s,
            low_cut_hz=low_cut_hz,
            high_cut_hz=high_cut_hz,
            notch_hz=notch_hz,
            baseline_stabilization=baseline_stabilization,
            reference=reference,
            channels=requested_channels,
            montage=montage,
            average_exclude=[item.strip() for item in average_exclude.split(",") if item.strip()] if average_exclude else None,
            custom_montage=_custom_montage(custom_montage),
        )
        _record_audit(request, "waveform.window", recording_id, {
            "start_s": start_s, "window_s": window_s, "low_cut_hz": low_cut_hz, "high_cut_hz": high_cut_hz,
            "notch_hz": notch_hz, "baseline_stabilization": baseline_stabilization, "reference": reference, "montage": montage, "channels": requested_channels,
            "average_exclude": payload["settings"].get("average_exclude", []),
            "custom_montage": payload["settings"].get("custom_montage", []),
        })
        return payload
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "WAVEFORM_WINDOW_INVALID", str(exc))


@router.get("/{recording_id}/spectrum")
def get_spectrum(
    recording_id: str,
    request: Request,
    start_s: float = Query(0.0, ge=0.0),
    window_s: float = Query(30.0, ge=4.0),
    channels: Optional[str] = Query(None),
) -> dict:
    """Return the current offline spectral PSD and band-power contract."""
    try:
        recording = _service(request).require_recording(recording_id)
        requested = [item.strip() for item in channels.split(",") if item.strip()] if channels else None
        payload = _spectral(request).load_spectrum(recording, start_s=start_s, window_s=window_s, channels=requested)
        _record_audit(request, "analysis.spectrum", recording_id, {"start_s": start_s, "window_s": window_s, "channels": requested or list(recording.channels), "algorithm_version": payload["algorithm_version"]})
        return payload
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "SPECTRUM_REQUEST_INVALID", str(exc))


@router.get("/{recording_id}/spectrogram")
def get_spectrogram(recording_id: str, request: Request, start_s: float = Query(0.0, ge=0.0), window_s: float = Query(30.0, ge=4.0), channels: Optional[str] = Query(None)) -> dict:
    try:
        recording = _service(request).require_recording(recording_id)
        requested = [item.strip() for item in channels.split(",") if item.strip()] if channels else None
        payload = _spectral(request).load_spectrogram(recording, start_s, window_s, requested)
        _record_audit(request, "analysis.spectrogram", recording_id, {"start_s": start_s, "window_s": window_s, "channels": requested or list(recording.channels)})
        return payload
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "SPECTROGRAM_REQUEST_INVALID", str(exc))


@router.post("/{recording_id}/spectrum/configured")
def get_configured_spectrum(recording_id: str, request: Request, config: AnalysisConfigRequest) -> dict:
    """Return configurable timing/channel analysis backed by frozen v3 math."""
    try:
        recording = _service(request).require_recording(recording_id)
        payload = _spectral(request).load_configured_spectrum(recording, config)
        _record_audit(request, "analysis.spectrum.configured", recording_id, {
            "requested_config": config.model_dump(mode="json"),
            "analysis_config_hash": payload["analysis_config_hash"],
        })
        return payload
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "SPECTRUM_REQUEST_INVALID", str(exc))


@router.post("/{recording_id}/spectrogram/configured")
def get_configured_spectrogram(recording_id: str, request: Request, config: AnalysisConfigRequest) -> dict:
    """Return configurable timing/channel spectrogram data."""
    try:
        recording = _service(request).require_recording(recording_id)
        payload = _spectral(request).load_configured_spectrogram(recording, config)
        _record_audit(request, "analysis.spectrogram.configured", recording_id, {"requested_config": config.model_dump(mode="json"), "analysis_config_hash": payload["analysis_config_hash"]})
        return payload
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "SPECTROGRAM_REQUEST_INVALID", str(exc))


@router.post("/{recording_id}/validations/spectral-reference", status_code=status.HTTP_201_CREATED)
def validate_spectral_reference(
    recording_id: str,
    payload: SpectralReferenceValidationRequest,
    request: Request,
) -> dict:
    """Persist an engineering-only, independently calculated PSD comparison."""
    try:
        recording = _service(request).require_recording(recording_id)
        validation = _spectral_reference_service(request).validate(recording, payload)
        _record_audit(request, "validation.spectral_reference", recording_id, {
            "start_s": payload.start_s,
            "end_s": payload.end_s,
            "channels": payload.channels,
            "validation_id": validation.validation_id,
            "kind": validation.kind,
        })
        return validation.model_dump(mode="json")
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except SpectralReferenceUnavailable as exc:
        return error_response(
            request, 422, "SPECTRAL_REFERENCE_UNAVAILABLE",
            f"独立频谱校验不可用：{exc.reason}",
        )


@router.get("/{recording_id}/algorithm-check")
def algorithm_check(
    recording_id: str,
    request: Request,
    time_s: float = Query(0.0, ge=0.0),
    low_cut_hz: float = Query(0.5, gt=0.0),
    high_cut_hz: float = Query(70.0, gt=0.0),
    notch_hz: Optional[float] = Query(None),
    baseline_stabilization: bool = Query(False),
    reference: str = Query("original"),
    montage: Optional[str] = Query(None),
    average_exclude: Optional[str] = Query(None),
    custom_montage: Optional[str] = Query(None),
    channels: Optional[str] = Query(None),
) -> dict:
    """Return one processed sample plus its montage formulas for diagnostics."""
    try:
        service = _service(request)
        recording = service.require_recording(recording_id)
        requested = [item.strip() for item in channels.split(",") if item.strip()] if channels else None
        payload = _waveform(request).load_window(
            recording, start_s=time_s, window_s=0.1, low_cut_hz=low_cut_hz,
            high_cut_hz=high_cut_hz, notch_hz=notch_hz, baseline_stabilization=baseline_stabilization, reference=reference,
            channels=requested, montage=montage,
            average_exclude=[item.strip() for item in average_exclude.split(",") if item.strip()] if average_exclude else None,
            custom_montage=_custom_montage(custom_montage),
        )
        definition = build_montage(
            payload["settings"]["montage"], list(recording.channels), requested,
            payload["settings"].get("average_exclude"), payload["settings"].get("custom_montage"),
        )
        values = {name: numbers[0] if numbers else None for name, numbers in payload["channels"].items()}
        response = {
            "time_s": payload["elapsed_s"][0] if payload["elapsed_s"] else time_s,
            "montage": payload["settings"]["montage"],
            "montage_label": definition.label,
            "average_participants": len(definition.required_channels) if definition.id != "average" else len(definition.required_channels) - len(definition.excluded_channels),
            "formulas": montage_formulas(definition),
            "values_uv": values,
            "settings": payload["settings"],
        }
        _record_audit(request, "waveform.algorithm_check", recording_id, {
            "time_s": time_s, "montage": response["montage"], "channels": requested,
            "low_cut_hz": low_cut_hz, "high_cut_hz": high_cut_hz, "notch_hz": notch_hz, "baseline_stabilization": baseline_stabilization,
            "average_exclude": payload["settings"].get("average_exclude", []),
            "custom_montage": payload["settings"].get("custom_montage", []),
        })
        return response
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except ValueError as exc:
        return error_response(request, 422, "ALGORITHM_CHECK_INVALID", str(exc))


