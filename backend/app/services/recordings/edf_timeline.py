"""Check EDF+/BDF+ timekeeping before using a contiguous sample index."""

from decimal import Decimal, InvalidOperation
from pathlib import Path
import re


class RecordingTimelineError(ValueError):
    code = "RECORDING_TIMELINE_INVALID"


def validate_record_timeline(path: Path) -> None:
    with path.open("rb") as stream:
        header = stream.read(256)
        marker = header[192:197]
        if marker not in (b"EDF+D", b"BDF+D"):
            return
        try:
            header_size = int(header[184:192])
            records = int(header[236:244])
            duration = Decimal(header[244:252].decode("ascii").strip())
            count = int(header[252:256])
            if count <= 0 or header_size != 256 * (count + 1) or not duration.is_finite() or duration <= 0:
                raise ValueError
            signal_header = stream.read(256 * count)
            if len(signal_header) != 256 * count:
                raise ValueError
            labels = [signal_header[i:i + 16].strip() for i in range(0, count * 16, 16)]
            annotation = labels.index(marker[:3] + b" Annotations")
            width = 3 if marker == b"BDF+D" else 2
            sizes = [width * int(signal_header[i:i + 8]) for i in range(count * 216, count * 224, 8)]
            stride = sum(sizes)
            if min(sizes) <= 0:
                raise ValueError
            actual, remainder = divmod(path.stat().st_size - header_size, stride)
            if remainder or actual <= 0 or records not in (-1, actual):
                raise ValueError
        except (ValueError, InvalidOperation) as exc:
            raise RecordingTimelineError("无法核实 EDF+D/BDF+D 的数据记录长度或时间标注通道。") from exc

        offset = header_size + sum(sizes[:annotation])
        for index in range(actual):
            stream.seek(offset + index * stride)
            # Only the first TAL in the first annotations signal marks the record onset.
            match = re.match(rb"([+-]\d+(?:\.\d+)?)\x14\x14\x00", stream.read(min(64, sizes[annotation])))
            if not match:
                raise RecordingTimelineError(f"第 {index + 1} 段缺少有效的起始时间标记。")
            onset = Decimal(match[1].decode("ascii"))
            if index == 0:
                origin = onset
            expected = origin + index * duration
            if onset != expected:
                raise RecordingTimelineError(
                    f"第 {index + 1} 段时间不连续，预计 {expected} s，实际 {onset} s。请按连续片段分别导入。"
                )
