"""Tests for vEpiSet MAT conversion provenance, units, axis rejection, and cancellation."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.io import savemat

from app.services.recordings.vepiset_mat import CHANNELS, RATE, VepisetImportError, convert_vepiset_safe


def _write_mat(path, data: np.ndarray, events=None):
    if events is None:
        events = np.array([["0.10", "0.50", "spike"], ["0.80", "0.00", "blink"]], dtype=str)
    savemat(str(path), {"eeg_data": data, "events": events})


@pytest.mark.parametrize("unit,scale", [("V", 1e-6), ("mV", 1e-3), ("uV", 1.0)])
def test_vepiset_equivalent_units_and_provenance(tmp_path, unit, scale):
    rng = np.random.default_rng(7)
    uv_signal = rng.normal(0.0, 25.0, size=(len(CHANNELS), RATE * 2)).astype(np.float64)
    src = tmp_path / f"sample_{unit}.mat"
    dst = tmp_path / f"sample_{unit}.bdf"
    _write_mat(src, uv_signal * scale)

    prov = convert_vepiset_safe(src, dst, unit)
    assert prov["converter_version"] == "vepiset-bdf-v3"
    assert prov["source_format"] == "vepiset_mat"
    assert prov["declared_unit"] == unit
    assert prov["axis_order"] == "channels_x_samples"
    assert prov["sampling_rate_hz"] == RATE
    assert prov["sample_count"] == RATE * 2
    assert prov["channel_count"] == len(CHANNELS)
    assert prov["event_count"] == 2
    assert prov["source_has_event_table"] is True
    assert len(prov["source_sha256"]) == 64
    assert len(prov["output_sha256"]) == 64
    assert prov["max_quantization_step_uv"] > 0
    assert dst.is_file() and dst.stat().st_size > 0


def test_vepiset_rejects_transposed_and_ambiguous_axes(tmp_path):
    src_transposed = tmp_path / "transposed.mat"
    _write_mat(src_transposed, np.zeros((RATE * 2, len(CHANNELS)), dtype=np.float64))
    with pytest.raises(VepisetImportError, match="VEPISET_AXIS_INVALID"):
        convert_vepiset_safe(src_transposed, tmp_path / "out1.bdf", "uV")

    src_square = tmp_path / "square.mat"
    _write_mat(src_square, np.zeros((len(CHANNELS), len(CHANNELS)), dtype=np.float64))
    with pytest.raises(VepisetImportError, match="VEPISET_AXIS_AMBIGUOUS"):
        convert_vepiset_safe(src_square, tmp_path / "out2.bdf", "uV")


def test_vepiset_rejects_bad_unit_and_respects_cancellation(tmp_path):
    src = tmp_path / "ok.mat"
    _write_mat(src, np.zeros((len(CHANNELS), RATE), dtype=np.float64))

    with pytest.raises(VepisetImportError, match="VEPISET_UNIT_INVALID"):
        convert_vepiset_safe(src, tmp_path / "bad.bdf", "nV")

    def _cancel():
        raise VepisetImportError("cancelled")

    with pytest.raises(VepisetImportError, match="cancelled"):
        convert_vepiset_safe(src, tmp_path / "cancelled.bdf", "uV", check_cancelled=_cancel)
    assert not (tmp_path / "cancelled.bdf").exists()


def test_vepiset_accepts_missing_and_empty_events(tmp_path):
    from app.services.recordings.recording_samples import read_edf_bdf_metadata

    data = np.zeros((len(CHANNELS), RATE * 2), dtype=np.float64)
    # 1. Missing events variable
    src_missing = tmp_path / "missing_events.mat"
    dst_missing = tmp_path / "missing_events.bdf"
    savemat(str(src_missing), {"eeg_data": data})
    prov = convert_vepiset_safe(src_missing, dst_missing, "uV")
    assert prov["event_count"] == 0
    assert prov["source_has_event_table"] is False
    sfreq, dur, chs, _, _ = read_edf_bdf_metadata(dst_missing)
    assert sfreq == RATE and dur == 2.0 and len(chs) == len(CHANNELS)

    # 2. Empty (0, 0) double events
    src_empty00 = tmp_path / "empty00.mat"
    savemat(str(src_empty00), {"eeg_data": data, "events": np.empty((0, 0), dtype=np.float64)})
    assert convert_vepiset_safe(src_empty00, tmp_path / "empty00.bdf", "uV")["event_count"] == 0

    # 3. Empty (0, 3) cell/object events
    src_empty03 = tmp_path / "empty03.mat"
    savemat(str(src_empty03), {"eeg_data": data, "events": np.empty((0, 3), dtype=object)})
    prov = convert_vepiset_safe(src_empty03, tmp_path / "empty03.bdf", "uV")
    assert prov["event_count"] == 0
    assert prov["source_has_event_table"] is True


def test_vepiset_accepts_cell_and_single_row_events_and_reports_bad_shape(tmp_path):
    import pyedflib

    data = np.zeros((len(CHANNELS), RATE * 2), dtype=np.float64)
    # 1. MATLAB cell (2, 3) with numeric timestamps and string labels
    cell_events = np.empty((2, 3), dtype=object)
    cell_events[0, 0], cell_events[0, 1], cell_events[0, 2] = 0.25, 0.5, "EyesClosed"
    cell_events[1, 0], cell_events[1, 1], cell_events[1, 2] = 1.0, 0.0, "Spike"
    src_cell = tmp_path / "cell_events.mat"
    dst_cell = tmp_path / "cell_events.bdf"
    savemat(str(src_cell), {"eeg_data": data, "events": cell_events})
    assert convert_vepiset_safe(src_cell, dst_cell, "uV")["event_count"] == 2
    with pyedflib.EdfReader(str(dst_cell)) as reader:
        onsets, durs, texts = reader.readAnnotations()
    np.testing.assert_allclose(onsets, [0.25, 1.0], atol=1e-4)
    np.testing.assert_allclose(durs, [0.5, 0.0], atol=1e-4)
    assert list(texts) == ["EyesClosed", "Spike"]

    # 2. Single-row 1D (3,) char event
    src_1d = tmp_path / "single_1d.mat"
    savemat(str(src_1d), {"eeg_data": data, "events": np.array(["0.5", "0.0", "Mark"], dtype=str)})
    assert convert_vepiset_safe(src_1d, tmp_path / "single_1d.bdf", "uV")["event_count"] == 1

    # 3. Malformed events must include diagnostic shape & kind
    src_bad = tmp_path / "bad_events.mat"
    savemat(str(src_bad), {"eeg_data": data, "events": np.zeros((2, 4), dtype=np.float64)})
    with pytest.raises(VepisetImportError, match=r"shape=\(2, 4\), kind=double"):
        convert_vepiset_safe(src_bad, tmp_path / "bad_events.bdf", "uV")


def test_vepiset_http_multichunk_stream_preserves_exact_bytes(tmp_path):
    import hashlib
    import json
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.vepiset_import import router as vepiset_router
    from app.services.recordings.recording_samples import read_edf_bdf_metadata

    rng = np.random.default_rng(11)
    data = rng.normal(0.0, 20.0, size=(len(CHANNELS), RATE * 2)).astype(np.float64)
    src = tmp_path / "stream.mat"
    _write_mat(src, data)
    raw = src.read_bytes()
    expected_sha = hashlib.sha256(raw).hexdigest()

    app = FastAPI()
    app.include_router(vepiset_router, prefix="/api/recordings")
    client = TestClient(app)

    def _chunked():
        step = 16384
        for offset in range(0, len(raw), step):
            yield raw[offset:offset + step]

    response = client.post("/api/recordings/vepiset/convert?unit=uV", content=_chunked())
    assert response.status_code == 200, response.text
    prov = json.loads(response.headers["X-Conversion-Provenance"])
    assert prov["source_sha256"] == expected_sha
    assert prov["event_count"] == 2

    out_bdf = tmp_path / "stream.bdf"
    out_bdf.write_bytes(response.content)
    sfreq, dur, chs, _, _ = read_edf_bdf_metadata(out_bdf)
    assert sfreq == RATE and dur == 2.0 and len(chs) == len(CHANNELS)


@pytest.mark.parametrize(
    "row, message",
    [([0.5, 0.0, 123], "名称缺失"), ([float("nan"), 0.0, "Spike"], "时间超出录音范围")],
)
def test_vepiset_rejects_invalid_event_rows_before_writing(tmp_path, row, message):
    source = tmp_path / "invalid_row.mat"
    destination = tmp_path / "invalid_row.bdf"
    _write_mat(source, np.zeros((len(CHANNELS), RATE)), np.array([row], dtype=object))

    with pytest.raises(VepisetImportError, match=f"第 1 行.*{message}"):
        convert_vepiset_safe(source, destination, "uV")
    assert not destination.exists()
