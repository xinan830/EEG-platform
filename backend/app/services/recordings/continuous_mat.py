"""Continuous MATLAB and embedded EEGLAB adapters. Never follow file names in uploaded data."""
from math import prod

import numpy as np
from scipy.io import loadmat, whosmat
from scipy.io.matlab import MatReadError
from app.services.recordings.physiological_identity_sources import edf_import_channel_role

from app.services.recordings.vepiset_mat import (
    MAX_EVENTS, MAX_UPLOAD_BYTES, VALID_UNITS, VepisetImportError, _load_and_validate_events,
    _sha256_file, write_continuous_bdf,
)


def _one(mapping, *names):
    found = [key for key in names if key in mapping]
    if len(found) != 1:
        raise ValueError(f"必须且只能提供一个字段：{' / '.join(names)}。")
    return found[0]


def _rows(value):
    if isinstance(value, dict):
        return [value]
    return list(np.asarray(value, dtype=object).reshape(-1))


def _rate(value):
    rate = float(value)
    if not rate.is_integer() or not 1 <= rate <= 65536:
        raise ValueError("采样率必须是明确的正整数 Hz，最高 65536 Hz。")
    return int(rate)


def _set_events(rows, rate, count):
    events = []
    if len(rows) > MAX_EVENTS:
        raise ValueError("事件数量超限。")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("SET 事件格式无效。")
        start = float(row["latency"]) - 1
        duration = float(row.get("duration", 0))
        label = str(row["type"]).strip()
        if label.casefold() == "boundary":
            raise ValueError("SET 包含不连续边界，不能作为连续录音导入。")
        if not (0 <= start < count and 0 <= duration <= count - start and label
                and len(label.encode()) <= 40 and all(c.isprintable() for c in label)):
            raise ValueError("SET 事件时间或名称无效。")
        events.append((start / rate, duration / rate, label))
    return events


def _read_set(path, fields):
    names = ["EEG"] if "EEG" in fields else ["data", "nbchan", "pnts", "trials", "srate", "chanlocs", "event"]
    values = loadmat(path, variable_names=names, simplify_cells=True)
    eeg = values.get("EEG", values)
    if not isinstance(eeg, dict) or eeg["trials"] != 1:
        raise ValueError("仅支持单段连续 EEGLAB SET。")
    if isinstance(eeg["data"], str):
        raise ValueError("SET 引用了外部数据，请在 EEGLAB 中保存为单文件 SET 后导入。")
    locations = _rows(eeg["chanlocs"])
    labels = [row["labels"] for row in locations]
    for row, label in zip(locations, labels, strict=True):
        kind = str(row.get("type", "")).strip().lower()
        if kind in {"", "[]", "eeg"}:
            continue
        if kind == "ekg":
            kind = "ecg"
        if kind != edf_import_channel_role(str(label), "eeg", "uV"):
            raise ValueError(f"SET 通道 {label} 的类型 {kind} 与标签不一致，无法安全转为 BDF+。")
    rate = _rate(eeg["srate"])
    data = np.asarray(eeg["data"])
    if data.ndim == 1 and len(labels) == 1:
        data = data[None, :]
    if data.shape != (eeg["nbchan"], eeg["pnts"]):
        raise ValueError("SET 数据形状与 nbchan、pnts 不一致。")
    return data, labels, rate, _set_events(_rows(eeg.get("event", [])), rate, data.shape[1]), "event" in eeg


def _read_mat(path, fields):
    key = _one(fields, "data", "eeg_data")
    rate_key = _one(fields, "sfreq", "srate", "fs", "sampling_rate_hz")
    label_key = _one(fields, "labels", "channel_labels", "ch_names")
    shape, kind = fields[key]
    if len(shape) != 2 or kind not in {"double", "single"} or shape[0] == shape[1]:
        raise ValueError("MAT 需要明确的浮点矩阵，行是通道，列是采样点。")
    values = loadmat(path, variable_names=[rate_key, label_key], simplify_cells=True)
    rate = _rate(values[rate_key])
    if np.ndim(values[label_key]) > 1:
        raise ValueError("MAT 标签应为一维名称列表。")
    labels = _rows(values[label_key])
    if len(labels) != shape[0]:
        raise ValueError("MAT 标签数量与矩阵行数不符，不自动转置。")
    events = _load_and_validate_events(path, fields, shape[1] / rate)
    return loadmat(path, variable_names=[key])[key], labels, rate, events, "events" in fields


def convert_continuous_safe(source, destination, unit, check_cancelled, layout):
    try:
        check_cancelled()
        digest = _sha256_file(source, check_cancelled)
        entries = whosmat(source)
        fields = {k: (shape, kind) for k, shape, kind in entries}
        if len(entries) != len(fields) or any(prod(shape) * 8 > MAX_UPLOAD_BYTES for _, shape, _ in entries):
            raise ValueError("MAT 变量重复或超过大小限制。")
        read = _read_set if layout == "eeglab_set" else _read_mat
        data, labels, rate, events, has_events = read(source, fields)
        if (data.ndim != 2 or data.dtype.kind != "f" or not 0 < data.size <= MAX_UPLOAD_BYTES // 8
                or not 1 <= len(labels) <= 512 or len(labels) != data.shape[0] or data.shape[1] > 3600 * rate):
            raise ValueError("仅支持最长一小时、最多 512 通道的连续浮点数据。")
        if any(not isinstance(v, str) for v in labels):
            raise ValueError("请提供每一行的原始通道标签。")
        labels = [v.strip() for v in labels]
        if (any(not v or len(v) > 16 or not v.isascii() or not v.isprintable() for v in labels)
                or len(set(v.casefold() for v in labels)) != len(labels)):
            raise ValueError("BDF+ 需要不重复的 1–16 位可打印 ASCII 通道标签。")
        if unit not in VALID_UNITS:
            raise ValueError("需要确认原始幅值单位。")
        check_cancelled()
        return write_continuous_bdf(destination, data.astype(float, copy=False), labels, rate, unit,
                                    events, has_events, layout, digest, check_cancelled)
    except (MatReadError, ValueError, TypeError, IndexError, OSError, NotImplementedError, KeyError, OverflowError) as exc:
        raise VepisetImportError(f"连续脑电转换失败：{exc}") from exc
