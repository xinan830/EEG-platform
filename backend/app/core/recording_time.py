"""Strict recording-relative sample boundaries; gaps never compress time."""

from __future__ import annotations

import math

INT64_MAX = (1 << 63) - 1
INT64_MIN = -(1 << 63)


def validate_sample_boundary(value: int) -> int:
    if type(value) is not int or not 0 <= value <= INT64_MAX:
        raise ValueError("sample boundary must be a nonnegative int64")
    return value


def sample_coordinate(seconds: float, rate_hz: float) -> float:
    """Recover an exact sample expressed as index / rate, without an epsilon.

    32.001 * 1000 is one ULP below 32001. Only snap if division
    reproduces the supplied seconds exactly. Preserve off-grid coordinates
    so callers can still enforce cursor floor or inward-only slicing.
    """
    product = seconds * rate_hz
    nearest = round(product)
    return float(nearest) if nearest / rate_hz == seconds else product


def floor_sample(seconds: float, rate_hz: float) -> int:
    return math.floor(sample_coordinate(seconds, rate_hz))


def exceeds_duration(start_s: float, end_s: float, maximum_s: float) -> bool:
    """Endpoint subtraction can overstate a grid-aligned span by one endpoint ULP."""
    return end_s - start_s > maximum_s + math.ulp(end_s)


def analysis_samples(
    start_s: float, rate_hz: float, total_samples: int, *,
    end_s: float | None = None, window_s: float | None = None,
    include_partial_last_sample: bool = False,
) -> tuple[int, int]:
    """Resolve recording-absolute [first, stop) without clipping the request.

    Review supplies sample-aligned endpoints or an exact sample-count duration.
    Preserve direct callers' off-grid rules: duration from a floored start,
    complete grid cells for state analysis, sample instants for source estimates.
    Empty ranges are reported by each solver with its own quality/error code.
    """
    if not math.isfinite(rate_hz) or rate_hz <= 0 or total_samples <= 0:
        raise ValueError("录音采样率或总样本数无效。")
    if not math.isfinite(start_s) or start_s < 0:
        raise ValueError("分析起点必须为非负有限秒数。")
    duration_s = total_samples / rate_hz
    if window_s is not None:
        if end_s is not None or not math.isfinite(window_s) or window_s <= 0:
            raise ValueError("必须单独指定有效的分析时长。")
        end_s = start_s + window_s
    elif end_s is None:
        end_s = duration_s
    if not math.isfinite(end_s) or start_s >= duration_s or end_s > duration_s + math.ulp(duration_s):
        raise ValueError(f"指定时间范围 [{start_s:.6f}, {end_s:.6f}) s 超出录音总时长 {duration_s:.6f} s。")
    if end_s <= start_s:
        raise ValueError("分析时间窗必须满足 0 <= start_s < end_s。")
    if window_s is not None:
        first = floor_sample(start_s, rate_hz)
        stop = first + round(window_s * rate_hz)
    else:
        first = math.ceil(sample_coordinate(start_s, rate_hz))
        # Only a one-ULP representation of the file endpoint may be normalized.
        limit = sample_coordinate(min(end_s, duration_s), rate_hz)
        stop = math.ceil(limit) if include_partial_last_sample else math.floor(limit)
    if stop > total_samples:
        raise ValueError("分析终点超出录音采样范围。")
    return first, stop


def covers_duration(start_s: float, end_s: float, minimum_s: float) -> bool:
    """Allow one endpoint ULP in a duration check, never move a sample boundary.

    At 200 Hz, [3, 803) is 4 s but 4.015 - 0.015 is slightly less.
    The actual frame must still supply the full required sample count.
    """
    return (math.isfinite(start_s) and math.isfinite(end_s) and end_s > start_s
            and end_s - start_s >= minimum_s - math.ulp(end_s))


def cursor_sample_from_seconds(seconds: float, sampling_rate_hz: int, duration_samples: int) -> int:
    """Floor a finite in-range cursor without epsilon or forward rounding."""
    validate_sample_boundary(duration_samples)
    if type(sampling_rate_hz) is not int or sampling_rate_hz <= 0:
        raise ValueError("sampling rate must be a positive integer")
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        raise ValueError("cursor seconds must be numeric")
    if not math.isfinite(seconds) or not 0 <= seconds <= duration_samples / sampling_rate_hz:
        raise ValueError("cursor seconds are outside the recording")
    product = seconds * sampling_rate_hz
    if not math.isfinite(product) or product >= 1 << 63:
        raise ValueError("cursor seconds exceed int64 precision; use sample coordinates")
    sample = floor_sample(seconds, sampling_rate_hz)
    if sample > duration_samples:
        raise ValueError("cursor sample is outside the recording")
    return sample


def relative_sample_from_counter(counter: int, first_counter: int) -> int:
    """Subtract validated monotonic device counters, retaining missing positions."""
    for value in (counter, first_counter):
        if type(value) is not int or not INT64_MIN <= value <= INT64_MAX:
            raise ValueError("device counter must be int64")
    return validate_sample_boundary(counter - first_counter)
