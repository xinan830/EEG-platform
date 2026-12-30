"""Convert the continuous vEpiSet MAT layout to a calibrated BDF+ working copy."""

from datetime import datetime
from math import ceil, gcd
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyedflib
from scipy.io import loadmat, whosmat
from scipy.io.matlab import MatReadError

# Row order and sampling rate from vepiset/vepiset_dataset, mat2npy.py.
CHANNELS = "Fp1 Fp2 F3 F4 C3 C4 P3 P4 O1 O2 F7 F8 T3 T4 T5 T6 Fz Cz Pz PG1 PG2 A1 A2 EKG1 EKG2 EMG1 EMG2 EMG3 EMG4".split()
RATE = 500
MAX_UPLOAD_BYTES = 512 * 1024 * 1024


class VepisetImportError(ValueError):
    """Structured domain error for invalid vEpiSet MAT payloads."""


class VepisetTempExport:
    """Owns a temporary converted BDF+ working copy and its cleanup hook."""

    def __init__(self, directory: TemporaryDirectory[str], output_path: Path) -> None:
        self._directory = directory
        self.output_path = output_path

    def cleanup(self) -> None:
        self._directory.cleanup()


def create_temp_export() -> tuple[VepisetTempExport, Path]:
    directory = TemporaryDirectory()
    root = Path(directory.name)
    return VepisetTempExport(directory, root / "signal.bdf"), root / "input.mat"


def append_mat_chunk(stream, chunk: bytes) -> None:
    if stream.tell() + len(chunk) > MAX_UPLOAD_BYTES:
        raise VepisetImportError("MAT 文件超过 512 MiB。")
    stream.write(chunk)


def convert_vepiset_safe(source: Path, destination: Path, unit: str) -> None:
    try:
        convert_vepiset(source, destination, unit)
    except (MatReadError, ValueError, TypeError, IndexError, OSError, NotImplementedError) as exc:
        raise VepisetImportError(str(exc)) from exc


def convert_vepiset(source, destination, unit):
    scale = {"V": 1e6, "mV": 1e3, "uV": 1}[unit]
    fields = {name: (shape, kind) for name, shape, kind in whosmat(source)}
    shape, kind = fields.get("eeg_data", ((), None))
    if (len(shape) != 2 or shape[0] != len(CHANNELS) or not 0 < shape[1] <= RATE * 3600
            or kind not in ("double", "single")):
        raise ValueError("需要 vEpiSet 连续记录，eeg_data 应为 29 行、500 Hz，最长 1 小时。")
    event_shape, event_kind = fields.get("events", ((), None))
    if len(event_shape) != 2 or event_shape[1] != 3 or event_kind != "char" or event_shape[0] > 100000:
        raise ValueError("缺少 vEpiSet 三列事件表，或事件表格式不符。")
    mat = loadmat(source, variable_names=["eeg_data", "events"])
    data = mat["eeg_data"]
    if np.iscomplexobj(data) or not np.isfinite(data).all():
        raise ValueError("脑电采样包含无效数值。")
    events = []
    for start, duration, label in mat["events"]:
        start, duration, label = float(start), float(duration), label.strip()
        if not (0 <= start < shape[1] / RATE and 0 <= duration <= shape[1] / RATE - start
                and label and len(label.encode("utf-8")) <= 40):
            raise ValueError("事件时间越界或事件文本无法完整保存。")
        events.append((start, duration, label))
    samples_per_record = gcd(shape[1], RATE)
    annotation_channels = max(1, ceil(len(events) / (shape[1] // samples_per_record)))
    if annotation_channels > 64:
        raise ValueError("事件数量超过 BDF+ 可保存的范围。")
    with pyedflib.EdfWriter(str(destination), len(CHANNELS), pyedflib.FILETYPE_BDFPLUS) as writer:
        writer.setStartdatetime(datetime(1985, 1, 1))  # MAT contains elapsed time only.
        if samples_per_record != RATE:
            writer.setDatarecordDuration(samples_per_record / RATE)
        writer.set_number_of_annotation_signals(annotation_channels)
        for i, label in enumerate(CHANNELS):
            limit = max(1, ceil(float(np.max(np.abs(data[i]))) * scale))
            if limit > 9999999:
                raise ValueError("幅值超过 BDF 量程，请核对 MAT 单位。")
            writer.setSignalHeader(i, dict(label=label, dimension="uV", sample_frequency=RATE,
                physical_min=-limit, physical_max=limit, digital_min=-8388608, digital_max=8388607,
                transducer="ECG" if label.startswith("EKG") else "EMG" if label.startswith("EMG") else "EEG",
                prefilter=""))
        writer.writeSamples(data * scale)
        for event in events:
            if writer.writeAnnotation(*event) < 0:
                raise ValueError("未能完整写入事件。")
