"""Sample-bound FAA reports: continuity, paired formulas, lifecycle and exact retention cap."""

from concurrent.futures import Future
from time import monotonic, sleep
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.services.live_analysis.faa_period_contracts import FaaPeriodStart, FaaPeriodFinish
from app.services.live_analysis.faa_periods import FaaPeriodService
from app.services.live_analysis.live_faa_algorithm import LiveFaaAlgorithm
from app.services.live_analysis.live_recording_access import (
    LiveRecordingAccessError, LiveRecordingAccessSession, LiveSourceIdentity,
)


def values(samples, sfreq=200):
    t = np.arange(samples) / sfreq
    left = 12e-6 * np.sin(2 * np.pi * 10 * t)
    return np.column_stack((left, 2 * left))


def source():
    session = LiveRecordingAccessSession(LiveSourceIdentity(uuid4().hex, "stream", "schema"),
                                         200, ("F3", "F4"), ("V", "V"), 400_000)
    session.append(0, values(200), 200)
    return session


@pytest.fixture
def service():
    service = FaaPeriodService()
    yield service
    service.shutdown()


def start(service, session, **options):
    request = FaaPeriodStart(period_id="eyes_open", label="睁眼", start_sample=200,
                             montage_revision=0, source_scope="preview", **options)
    return service.start(session, request)


def wait(service, session, period="eyes_open"):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        result = service.get(session.identity.acquisition_session_id, period)
        if result.state not in ("collecting", "running"):
            return result
        sleep(.001)
    raise AssertionError("FAA report did not complete")


@pytest.mark.parametrize(("seconds", "expected", "epochs"), [(22, "unavailable", 9), (23, "ready", 10)])
def test_discard_before_epoch_count_22_vs_23_seconds(service, seconds, expected, epochs):
    session = source()
    sid = session.identity.acquisition_session_id
    start(service, session)
    stop = 200 + seconds * 200
    session.append(200, values(seconds * 200), seconds * 200)
    service.capture(session, 200, stop, recording=False)
    finish = FaaPeriodFinish(end_sample=stop, montage_revision=0)
    service.finish(sid, "eyes_open", finish)
    result = wait(service, session)
    assert result.state == expected
    assert result.total_epochs == epochs
    assert result.provenance["duration_s"] == seconds
    assert result.provenance["analyzed_s"] == seconds - 12
    assert result.provenance["scientific_pipeline"]["shared_preprocessing"]["scope"] == "period_local_zero_phase_before_discard"
    assert service.finish(sid, "eyes_open", finish) == result  # idempotent same boundary
    with pytest.raises(LiveRecordingAccessError, match="其他边界"):
        service.finish(sid, "eyes_open", FaaPeriodFinish(end_sample=stop - 1, montage_revision=0))
    if expected == "ready":
        assert result.value == pytest.approx(np.log(4), abs=1e-10)
        assert result.left_alpha_uv2 > 0
        assert result.right_alpha_uv2 == pytest.approx(4 * result.left_alpha_uv2)
    else:
        assert result.value is None
        assert result.failure_code == "FAA_QUALITY_GATE_FAILED"


@pytest.mark.parametrize("kind", ["gap", "nan", "montage", "pause"])
def test_discontinuities_interrupt_and_release_period_buffers(service, kind):
    session = source()
    if kind == "pause":
        service.capture(session, 0, 200, recording=True)
        service.start(session, FaaPeriodStart(period_id="eyes_open", label="录制", start_sample=200,
            montage_revision=0, source_scope="recording"))
    else:
        start(service, session)
    first = 250 if kind == "gap" else 200
    batch = values(200)
    if kind == "nan":
        batch[10, 0] = np.nan
    if kind == "montage":
        session.set_montage({"DerivedChannels": [
            {"Name": name, "PositiveLabel": name, "NegativeKind": 0, "NegativeLabels": [], "DisplayOrder": index}
            for index, name in enumerate(("F3", "F4"))]}, 1, 200)
    session.append(first, batch, len(batch))
    service.capture(session, first, first + len(batch), recording=kind != "pause")
    result = service.get(session.identity.acquisition_session_id, "eyes_open")
    assert result.state == "interrupted" and result.value is None
    assert result.failure_code in {"FAA_PERIOD_SOURCE_GAP", "FAA_PERIOD_MONTAGE_CHANGED", "FAA_PERIOD_RECORDING_PAUSED"}
    assert not service._periods[session.identity.acquisition_session_id, "eyes_open"].chunks


def test_recording_scope_cannot_backfill_preview_or_cross_session(service):
    session = source()
    sid = session.identity.acquisition_session_id
    with pytest.raises(LiveRecordingAccessError, match="连续录制"):
        service.start(session, FaaPeriodStart(period_id="rec", label="录制", start_sample=200,
            montage_revision=0, source_scope="recording"))
    start(service, session)
    with pytest.raises(LiveRecordingAccessError, match="活动时段"):
        service.start(session, FaaPeriodStart(period_id="nested", label="睁眼", start_sample=200,
            montage_revision=0, source_scope="preview"))
    with pytest.raises(LiveRecordingAccessError, match="不存在"):
        service.get(uuid4().hex, "eyes_open")
    service.close_session(sid)
    with pytest.raises(LiveRecordingAccessError, match="不存在"):
        service.get(sid, "eyes_open")


def test_1800_second_limit_slices_last_chunk_and_fences_cancelled_completion(service, monkeypatch):
    session = source()
    start(service, session, discard_s=0)
    jobs = []
    monkeypatch.setattr(service._workers, "submit", lambda fn, period, raw: jobs.append((period, raw)) or Future())
    count = 1801 * 200
    session.append(200, values(count), count)
    service.capture(session, 200, 200 + count, recording=False)
    result = service.get(session.identity.acquisition_session_id, "eyes_open")
    assert result.state == "running" and result.truncated
    assert result.end_sample - result.start_sample == 1800 * 200
    period, captured = jobs[0]
    assert captured.shape == (1800 * 200, 2)
    service.cancel(session.identity.acquisition_session_id, "eyes_open")
    assert period.future.cancelled()
    # Even an already running worker cannot publish after its owning period is removed.
    service._compute(period, captured)
    with pytest.raises(LiveRecordingAccessError, match="不存在"):
        service.get(session.identity.acquisition_session_id, "eyes_open")


def test_live_rolling_uses_formula_verified_roles_and_explicit_identity():
    session = source()
    session.append(200, values(20 * 200), 20 * 200)
    algorithm = LiveFaaAlgorithm()
    config, plan = algorithm.configure(session, {"channels": ["f4", "f3"], "notch_hz": None})
    assert plan.channels == ("F3", "F4")
    result = algorithm.calculate(session.identity.acquisition_session_id, session.read_samples(200, 4200, plan.channels), config, 0)
    assert result.value == pytest.approx(np.log(4), abs=1e-10)
    assert result.scientific_identity == "official-faa-v3"
    assert result.evidence["faa_evidence"]["discard_s"] == 0
    assert result.provenance["scope"] == "rolling_window"
    session.set_montage({"DerivedChannels": [
        {"Name": "F3-AVG", "PositiveLabel": "F3", "NegativeKind": 1, "NegativeLabels": ["F4"], "DisplayOrder": 0},
        {"Name": "F4-AVG", "PositiveLabel": "F4", "NegativeKind": 0, "NegativeLabels": [], "DisplayOrder": 1},
    ]}, 1, 4200)
    with pytest.raises(LiveRecordingAccessError, match="ELECTRODE_ROLES_UNAVAILABLE"):
        algorithm.configure(session, {})


def test_period_api_schema_status_and_session_isolation(service, monkeypatch):
    from app.main import app
    monkeypatch.setattr(app.state, "faa_period_service", service)
    sid = uuid4().hex
    client = TestClient(app)
    path = f"/api/live-recordings/sessions/{sid}"
    assert client.post("/api/live-recordings/sessions", json={"session_id": sid, "stream_revision": "a",
        "schema_revision": "a", "sampling_rate_hz": 200, "channel_names": ["F3", "F4"],
        "channel_units": ["V", "V"]}).status_code == 201
    try:
        assert client.post(path + "/batches/binary?first_sample_counter=0&sample_count=200&recording=true",
                           content=values(200).astype("<f8").tobytes()).status_code == 200
        request = {"schema_version": "faa-period-start-v1", "period_id": "p", "label": "睁眼",
                   "start_sample": 200, "montage_revision": 0, "source_scope": "recording"}
        response = client.post(path + "/faa-periods", json=request)
        assert response.status_code == 201
        assert response.json()["schema_version"] == "faa-period-result-v1"
        assert response.json()["discard_s"] == 12
        assert client.post(path + "/faa-periods", json=request).status_code == 409
        invalid = client.post(path + "/faa-periods/p/finish", json={"end_sample": 199, "montage_revision": 0})
        assert invalid.status_code == 422 and invalid.json()["code"] == "FAA_PERIOD_RANGE_INVALID"
        assert client.get(path + "/faa-periods/unknown").status_code == 404
        assert client.delete(path + "/faa-periods/p").status_code == 204
        assert client.get(path + "/faa-periods/p").status_code == 404
    finally:
        client.delete(path)
