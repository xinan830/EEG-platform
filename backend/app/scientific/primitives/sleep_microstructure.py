"""Detect YASA sleep events on the recording sample grid."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Literal, Sequence

import numpy as np

from .sleep_staging import SleepStagingUnavailableError

logger = logging.getLogger(__name__)
STAGES = {2: "N2", 3: "N3"}
SleepEventKind = Literal["spindle", "slow_wave"]


@dataclass(frozen=True)
class SleepEvent:
    kind: SleepEventKind
    stage: str
    start_s: float
    peak_s: float
    end_s: float
    duration_s: float
    amplitude_uv: float
    frequency_hz: float | None = None
    negative_peak_uv: float | None = None
    slope_uv_per_s: float | None = None


def build_sleep_event_mask(
    sample_count: int,
    rate: float,
    epochs: Sequence[tuple[float, float, str]],
    rejected: Sequence[tuple[int, int]],
) -> np.ndarray:
    hypno = np.full(sample_count, -1, dtype=np.int8)
    codes = {stage: code for code, stage in STAGES.items()}
    for start, end, stage in epochs:
        if stage in codes:
            hypno[math.ceil(start * rate):math.ceil(end * rate)] = codes[stage]
    for start_sample, end_sample in rejected:
        hypno[max(0, start_sample):min(sample_count, end_sample)] = -1
    return hypno


def _read_events(result, kind: SleepEventKind, hypno: np.ndarray, rate: float) -> list[SleepEvent]:
    if result is None:
        return []
    events = []
    for row in result.summary().to_dict("records"):
        spindle = kind == "spindle"
        start = float(row["Start"])
        peak = float(row["Peak" if spindle else "NegPeak"])
        end = float(row["End"])
        amplitude = float(row["Amplitude" if spindle else "PTP"])
        frequency = float(row["Frequency"]) if spindle else None
        negative_peak = None if spindle else float(row["ValNegPeak"])
        slope = None if spindle else float(row["Slope"])
        if not all(math.isfinite(value) for value in (start, peak, end, amplitude, frequency, negative_peak, slope)
                   if value is not None) or not 0 <= start <= peak <= end or end <= start:
            continue
        # YASA reports timestamps of samples, including both endpoints.
        first, last = round(start * rate), round(end * rate)
        if last >= len(hypno):
            continue
        code = int(hypno[first])
        if code not in STAGES or not np.all(hypno[first:last + 1] == code):
            continue
        events.append(SleepEvent(kind, STAGES[code], start, peak, end, end - start,
                                 amplitude, frequency, negative_peak, slope))
    return events


def run_yasa_sleep_events(
    signal_v: np.ndarray, rate: float, channel: str, hypno: np.ndarray,
) -> tuple[str, list[SleepEvent]]:
    try:
        import yasa

        if not np.any(hypno >= 0):
            return yasa.__version__, []
        data_uv = np.asarray(signal_v, dtype=np.float64) * 1e6
        if not np.isfinite(data_uv).all():
            raise SleepStagingUnavailableError("SLEEP_MICROSTRUCTURE_INVALID_SIGNAL", "主 EEG 存在非有限值。")
        # YASA returns None for both invalid amplitude and a valid empty result.
        std = float(yasa.others.trimbothstd(data_uv, cut=0.05))
        if not 0.1 < std < 1000:
            raise SleepStagingUnavailableError(
                "SLEEP_MICROSTRUCTURE_INVALID_AMPLITUDE",
                f"主 EEG 修剪标准差为 {std:.3g} µV，超出 YASA 检测输入范围（0.1–1000 µV）。",
            )
        options = dict(sf=rate, ch_names=[channel], hypno=hypno, include=tuple(STAGES))
        events = _read_events(yasa.spindles_detect(data_uv, **options), "spindle", hypno, rate)
        events.extend(_read_events(yasa.sw_detect(data_uv, **options), "slow_wave", hypno, rate))
        return yasa.__version__, sorted(events, key=lambda event: event.peak_s)
    except SleepStagingUnavailableError:
        raise
    except Exception as exc:
        logger.exception("YASA sleep microstructure detection failed")
        raise SleepStagingUnavailableError(
            "SLEEP_MICROSTRUCTURE_ENGINE_FAILED", "YASA 睡眠微结构检测失败。",
        ) from exc
