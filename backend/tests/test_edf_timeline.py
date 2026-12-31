"""Exercise actual record timekeeping signals at the import and session boundaries."""

import numpy as np
import pyedflib
import pytest
from fastapi.testclient import TestClient

from app.services.recordings.recording_access import RecordingAccessError
from app.services.recordings.recordings import RecordingService
from recording_api_fixtures import recording_api_app


@pytest.mark.parametrize("extension", ["edf", "bdf"])
def test_discontinuous_header_requires_contiguous_record_times(tmp_path, extension):
    source = tmp_path / f"sample.{extension}"
    fmt = pyedflib.FILETYPE_EDFPLUS if extension == "edf" else pyedflib.FILETYPE_BDFPLUS
    with pyedflib.EdfWriter(str(source), 1, fmt) as writer:
        writer.setSignalHeader(0, dict(label="F3", dimension="uV", sample_frequency=100,
                                      physical_min=-100, physical_max=100, digital_min=-32768,
                                      digital_max=32767, transducer="", prefilter=""))
        writer.writeSamples([np.linspace(-10, 10, 300)])
    raw = bytearray(source.read_bytes())
    raw[196] = ord("D")
    service = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    with TestClient(recording_api_app(service)) as client:
        def upload():
            return client.post("/api/recordings/import", files={"file": (source.name, bytes(raw))})

        accepted = upload()
        assert accepted.status_code == 201, accepted.text
        recording = service.require_recording(accepted.json()["id"])
        path = service.storage_dir / recording.stored_name
        with service.open_access_session(recording) as session:
            assert session.read_samples(98, 102).values_v.shape == (4, 1)
        second = raw.index(b"+1\x14\x14")
        for marker in (b"+3", b"+0", b"xx"):
            raw[second:second + 2] = marker
            rejected = upload()
            assert rejected.status_code == 422, rejected.text
            assert rejected.json()["code"] == "RECORDING_TIMELINE_INVALID"
        assert len(service.list_recordings()) == 1
        path.write_bytes(raw)
        with pytest.raises(RecordingAccessError) as error:
            service.open_access_session(recording, verify_content_hash=False)
        assert error.value.code == "RECORDING_TIMELINE_INVALID"
