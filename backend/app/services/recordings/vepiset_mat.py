"""Convert the continuous vEpiSet MAT layout to a calibrated BDF+ working copy."""

from datetime import datetime
import hashlib
from math import ceil, gcd
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable

import numpy as np
import pyedflib
from scipy.io import loadmat, whosmat
from scipy.io.matlab import MatReadError

# Row order and sampling rate from vepiset/vepiset_dataset, mat2npy.py.
CHANNELS = "Fp1 Fp2 F3 F4 C3 C4 P3 P4 O1 O2 F7 F8 T3 T4 T5 T6 Fz Cz Pz PG1 PG2 A1 A2 EKG1 EKG2 EMG1 EMG2 EMG3 EMG4".split()
RATE = 500
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
CONVERTER_VERSION = "vepiset-bdf-v3"
MAX_EVENTS = 100_000
VALID_UNITS = {"V": 1e6, "mV": 1e3, "uV": 1.0}


def _sha256_file(path: Path, check_cancelled: Callable[[], None] | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            if check_cancelled is not None:
                check_cancelled()
            digest.update(block)
    return digest.hexdigest()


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


def convert_vepiset_safe(
    source: Path,
    destination: Path,
    unit: str,
    check_cancelled: Callable[[], None] | None = None,
) -> dict[str, object]:
    try:
        return convert_vepiset(source, destination, unit, check_cancelled=check_cancelled)
    except (MatReadError, ValueError, TypeError, IndexError, OSError, NotImplementedError, KeyError) as exc:
        raise VepisetImportError(str(exc)) from exc


def _unwrap_event_scalar(value):
    while isinstance(value, np.ndarray):
        if value.size != 1:
            raise ValueError("事件表单元格包含多元素数组，无法解析为标量。")
        value = value.item()
    return value


def _load_and_validate_events(source_path: Path, fields: dict, duration_s: float) -> list[tuple[float, float, str]]:
    if "events" not in fields:
        return []
    event_shape, event_kind = fields["events"]
    if event_shape in {(0,), (0, 0), (0, 3), (1, 0)}:
        return []
    rows_and_columns = (1, 3) if event_shape == (3,) else event_shape[:2]
    if (
        event_kind not in {"char", "cell"}
        or len(event_shape) > (3 if event_kind == "char" else 2)
        or len(rows_and_columns) != 2
        or rows_and_columns[1] != 3
        or not 0 < rows_and_columns[0] <= MAX_EVENTS
    ):
        raise ValueError(
            f"vEpiSet 事件表应包含起始秒、持续秒和名称三列（events: shape={event_shape}, kind={event_kind}）。"
        )
    raw_events = loadmat(source_path, variable_names=["events"])["events"]
    if raw_events.shape == (3,):
        raw_events = raw_events.reshape(1, 3)
    char_cube = event_kind == "char" and raw_events.ndim == 3
    if raw_events.shape[:2] != rows_and_columns or (raw_events.ndim != 2 and not char_cube):
        raise ValueError("vEpiSet 事件表读取结果与文件头不一致。")
    events: list[tuple[float, float, str]] = []
    for row_number, row in enumerate(raw_events, start=1):
        raw_start, raw_duration, raw_label = (
            ("".join(value) if char_cube else _unwrap_event_scalar(value)) for value in row
        )
        try:
            start, duration = float(raw_start), float(raw_duration)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"vEpiSet 事件表第 {row_number} 行的起始时间和持续时间必须是秒数。") from exc
        label = raw_label.strip() if isinstance(raw_label, str) else ""
        if not (0 <= start < duration_s and 0 <= duration <= duration_s - start):
            raise ValueError(f"vEpiSet 事件表第 {row_number} 行时间超出录音范围。")
        if not label or len(label.encode("utf-8")) > 40 or any(ord(char) < 32 for char in label):
            raise ValueError(f"vEpiSet 事件表第 {row_number} 行名称缺失或无法完整保存。")
        events.append((start, duration, label))
    return events


def convert_vepiset(
    source,
    destination,
    unit,
    *,
    check_cancelled: Callable[[], None] | None = None,
) -> dict[str, object]:
    if unit not in VALID_UNITS:
        raise ValueError(f"VEPISET_UNIT_INVALID: 不支持的 MAT 单位 {unit!r}，仅支持 V、mV、uV。")
    if check_cancelled is not None:
        check_cancelled()
    source_path = Path(source)
    source_sha256 = _sha256_file(source_path, check_cancelled)
    fields = {name: (shape, kind) for name, shape, kind in whosmat(source_path)}
    shape, kind = fields.get("eeg_data", ((), None))
    if len(shape) == 2 and shape[0] == len(CHANNELS) and shape[1] == len(CHANNELS):
        raise ValueError("VEPISET_AXIS_AMBIGUOUS: 29×29 矩阵轴向不明确，禁止自动猜测通道与时间轴。")
    if len(shape) == 2 and shape[1] == len(CHANNELS) and shape[0] != len(CHANNELS):
        raise ValueError("VEPISET_AXIS_INVALID: eeg_data 轴向错误，应为 29×N（通道×样本），不支持转置矩阵。")
    if (len(shape) != 2 or shape[0] != len(CHANNELS) or not 0 < shape[1] <= RATE * 3600
            or kind not in ("double", "single")):
        raise ValueError("需要 vEpiSet 连续记录，eeg_data 应为 29 行、500 Hz，最长 1 小时。")
    duration_s = shape[1] / RATE
    if check_cancelled is not None:
        check_cancelled()
    events = _load_and_validate_events(source_path, fields, duration_s)
    if check_cancelled is not None:
        check_cancelled()
    data = loadmat(source_path, variable_names=["eeg_data"])["eeg_data"]
    return write_continuous_bdf(destination, data, CHANNELS, RATE, unit, events, "events" in fields,
                                "vepiset_mat", source_sha256, check_cancelled)


def write_continuous_bdf(destination, data, labels, rate, unit, events, has_events,
                         source_format, source_sha256, check_cancelled=None):
    dest_path = Path(destination)
    shape = data.shape
    scale = VALID_UNITS[unit]
    if np.iscomplexobj(data) or not np.isfinite(data).all():
        raise ValueError("脑电采样包含无效数值。")
    samples_per_record = gcd(shape[1], rate)
    if (samples_per_record * 100000) % rate or samples_per_record * 1000 < rate:
        raise ValueError("BDF+ 无法精确表示这段数据的采样时间，未截断或补零。")
    annotation_channels = max(1, ceil(len(events) / (shape[1] // samples_per_record)))
    if annotation_channels > 64:
        raise ValueError("事件数量超过 BDF+ 可保存的范围。")
    max_step_uv = 0.0
    with pyedflib.EdfWriter(str(dest_path), len(labels), pyedflib.FILETYPE_BDFPLUS) as writer:
        writer.setStartdatetime(datetime(1985, 1, 1))  # MAT contains elapsed time only.
        if samples_per_record != rate:
            writer.setDatarecordDuration(samples_per_record / rate)
        writer.set_number_of_annotation_signals(annotation_channels)
        for i, label in enumerate(labels):
            limit = max(1, ceil(float(np.max(np.abs(data[i]))) * scale))
            if limit > 9999999:
                raise ValueError("幅值超过 BDF 量程，请核对 MAT 单位。")
            step_uv = (2.0 * limit) / float(8388607 - (-8388608))
            if step_uv > max_step_uv:
                max_step_uv = step_uv
            writer.setSignalHeader(i, dict(label=label, dimension="uV", sample_frequency=rate,
                physical_min=-limit, physical_max=limit, digital_min=-8388608, digital_max=8388607,
                transducer=("ECG" if label.startswith("EKG") else "EMG" if label.startswith("EMG") else "EEG")
                if source_format == "vepiset_mat" else "",
                prefilter=""))
        if check_cancelled is not None:
            check_cancelled()
        writer.writeSamples(data * scale)
        for event in events:
            if writer.writeAnnotation(*event) < 0:
                raise ValueError("未能完整写入事件。")
    with pyedflib.EdfReader(str(dest_path)) as reader:
        starts, durations, names = reader.readAnnotations()
        if (reader.getSignalLabels() != list(labels) or not np.all(reader.getNSamples() == shape[1])
                or not np.allclose(reader.getSampleFrequencies(), rate, rtol=0, atol=1e-9)
                or list(names) != [event[2] for event in events]
                or not np.allclose(starts, [event[0] for event in events], rtol=0, atol=0.000051)
                or not np.allclose(durations, [event[1] for event in events], rtol=0, atol=0.000051)):
            raise ValueError("转换后通道、采样点或标注时间不一致，已终止导入。")
    output_sha256 = _sha256_file(dest_path, check_cancelled)
    return {
        "converter_version": CONVERTER_VERSION if source_format == "vepiset_mat" else "continuous-bdf-v1",
        "source_format": source_format,
        "source_sha256": source_sha256,
        "output_sha256": output_sha256,
        "declared_unit": unit,
        "axis_order": "channels_x_samples",
        "sampling_rate_hz": rate,
        "sample_count": int(shape[1]),
        "channel_count": len(labels),
        "source_has_event_table": has_events,
        "event_count": len(events),
        "max_quantization_step_uv": round(max_step_uv, 8),
    }
