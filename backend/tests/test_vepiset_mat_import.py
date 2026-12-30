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
    assert prov["converter_version"] == "vepiset-bdf-v2"
    assert prov["source_format"] == "vepiset_mat"
    assert prov["declared_unit"] == unit
    assert prov["axis_order"] == "channels_x_samples"
    assert prov["sampling_rate_hz"] == RATE
    assert prov["sample_count"] == RATE * 2
    assert prov["channel_count"] == len(CHANNELS)
    assert prov["event_count"] == 2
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
