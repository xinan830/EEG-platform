"""Recording-relative raw windows. Both representations share the access session."""
from fastapi import APIRouter, Query, Request, Response

from app.core.api_contract import error_response
from app.models.recording import RawSampleRangeResponse
from app.services.recordings.recording_access import RecordingAccessError
from app.services.recordings.recording_samples import finite_values_or_none

router = APIRouter()
MAX_RAW_SAMPLE_CELLS = 500_000
BINARY_TYPE = "application/vnd.brain.raw-f64le-v1"


@router.get("/{recording_id}/raw-samples", response_model=RawSampleRangeResponse,
            responses={200: {"content": {BINARY_TYPE: {"schema": {"type": "string", "format": "binary"}}}}})
def get_raw_samples(
    recording_id: str,
    request: Request,
    start_sample: int = Query(ge=0),
    end_sample: int = Query(gt=0),
) -> RawSampleRangeResponse | Response:
    try:
        recording = request.app.state.recording_service.require_recording(recording_id)
        with request.app.state.recording_service.open_access_session(recording, scientific_channels=False) as session:
            channel_count = len(session.channel_names)
            if (end_sample > session.sample_count or end_sample <= start_sample
                    or (end_sample - start_sample) * channel_count > MAX_RAW_SAMPLE_CELLS):
                return error_response(request, 422, "SAMPLE_RANGE_INVALID", "样本范围无效或超过单次读取上限。")
            block = session.read_samples(start_sample, end_sample)
        binary = request.headers.get("accept") == BINARY_TYPE
        result = RawSampleRangeResponse(
            recording_id=recording_id, start_sample=start_sample, end_sample=end_sample,
            sampling_rate_hz=block.sampling_rate_hz, channels=list(block.channel_names),
            channel_units=list(block.channel_units),
            values_v=[] if binary else finite_values_or_none(block.values_v),
            unavailable_intervals=[{
                "start_sample": item.start_sample, "end_sample": item.end_sample,
                "reason": item.reason, "channels": list(item.channels),
            } for item in block.unavailable_intervals],
        )
        if not binary:
            return result
        header = result.model_dump_json().encode("utf-8")
        samples = block.values_v.astype("<f8", copy=False).tobytes(order="C")
        return Response(len(header).to_bytes(4, "little") + header + samples,
                        media_type=BINARY_TYPE, headers={"Vary": "Accept"})
    except KeyError:
        return error_response(request, 404, "RECORDING_NOT_FOUND", "录制文件不存在")
    except RecordingAccessError as exc:
        return error_response(request, 422 if exc.code.endswith("INVALID") else 409, exc.code, str(exc))
