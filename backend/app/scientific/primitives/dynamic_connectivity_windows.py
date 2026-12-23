"""Sample-grid sliding window generation and static connectivity reuse for dynamic states."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable, Mapping, Sequence

import numpy as np

from app.core.recording_time import floor_sample, sample_coordinate
from app.scientific.primitives.connectivity import (
    BAND_LABELS,
    BAND_RANGES_HZ,
    ConnectivityUnavailableError,
    MIN_CLEAN_EPOCHS,
    compute_functional_connectivity,
)

DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION = "dynamic-connectivity-states-v3"
MAX_DYNAMIC_WINDOWS = 20_000


@dataclass(frozen=True)
class SampleGridSpec:
    sfreq_hz: float
    start_sample: int
    end_sample: int
    window_samples: int
    step_samples: int
    windows: tuple[tuple[int, int, int], ...]  # (grid_index, win_start, win_end)

    @property
    def effective_window_s(self) -> float:
        return self.window_samples / self.sfreq_hz

    @property
    def effective_step_s(self) -> float:
        return self.step_samples / self.sfreq_hz


@dataclass(frozen=True)
class WindowConnectivityRecord:
    grid_index: int
    start_sample: int
    end_sample: int
    start_s: float
    end_s: float
    center_s: float
    available: bool
    unavailable_reason: str | None
    upper_edges: np.ndarray | None
    mean_strength: float | None
    clean_epoch_count: int | None
    epoch_count: int | None


def min_window_duration_for_band(band: str, sfreq_hz: float) -> tuple[int, float]:
    """Return (min_samples, min_seconds) required by static connectivity for `band` at `sfreq_hz`."""
    if band not in BAND_RANGES_HZ:
        raise ValueError(f"不支持的频段: {band}")
    if not math.isfinite(sfreq_hz) or sfreq_hz <= 0.0:
        raise ValueError("采样率必须为正数。")
    low_hz, high_hz = BAND_RANGES_HZ[band]
    if high_hz >= float(sfreq_hz) * 0.5:
        raise ConnectivityUnavailableError(
            "BAND_EXCEEDS_NYQUIST",
            f"目标频段上限 {high_hz:g} Hz 超出奈奎斯特频率 {sfreq_hz * 0.5:g} Hz。",
        )
    ep_n = int(math.ceil(max(2.0, 5.0 / low_hz) * float(sfreq_hz)))
    min_samples = MIN_CLEAN_EPOCHS * ep_n
    return min_samples, float(min_samples / float(sfreq_hz))


def generate_sample_grid(
    *,
    start_s: float,
    end_s: float | None,
    total_samples: int,
    sfreq_hz: float,
    window_s: float,
    step_s: float,
) -> SampleGridSpec:
    """Build exact integer sample windows inside [start_s, end_s]; omit final partial window."""
    if not math.isfinite(sfreq_hz) or sfreq_hz <= 0.0:
        raise ValueError("采样率必须为正数。")
    if not math.isfinite(start_s) or (end_s is not None and not math.isfinite(end_s)):
        raise ValueError("start_s 和 end_s 必须为有限数值。")
    if not math.isfinite(window_s) or not math.isfinite(step_s):
        raise ValueError("window_s 和 step_s 必须为有限数值。")
    req_start = max(0, math.ceil(sample_coordinate(float(start_s), sfreq_hz)))
    req_end = total_samples if end_s is None else min(total_samples, floor_sample(float(end_s), sfreq_hz))
    win_n = int(round(float(window_s) * sfreq_hz))
    step_n = max(1, int(round(float(step_s) * sfreq_hz)))
    if win_n < 2 or req_end - req_start < win_n:
        raise ConnectivityUnavailableError("INSUFFICIENT_WINDOW_DURATION", "请求区间不足一个完整滑窗。")

    windows: list[tuple[int, int, int]] = []
    idx = 0
    pos = req_start
    while pos + win_n <= req_end:
        windows.append((idx, pos, pos + win_n))
        if len(windows) > MAX_DYNAMIC_WINDOWS:
            raise ConnectivityUnavailableError(
                "MAX_WINDOWS_EXCEEDED",
                f"滑窗数量超过上限 ({MAX_DYNAMIC_WINDOWS})，请缩短区间或增大步长。",
            )
        idx += 1
        pos += step_n

    return SampleGridSpec(
        sfreq_hz=float(sfreq_hz),
        start_sample=req_start,
        end_sample=req_end,
        window_samples=win_n,
        step_samples=step_n,
        windows=tuple(windows),
    )


def _overlaps_any(start: int, end: int, intervals: Sequence[tuple[int, int]]) -> bool:
    for s, e in intervals:
        if start < e and end > s:
            return True
    return False


def extract_windowed_connectivity(
    values_v: np.ndarray,
    sfreq_hz: float,
    channel_names: Sequence[str],
    grid: SampleGridSpec,
    *,
    metric: str = "wpli",
    band: str = "alpha",
    artifact_peak_uv: float | None = 300.0,
    bad_intervals_samples: Sequence[tuple[int, int]] = (),
    channel_bad_intervals_samples: Mapping[str, Sequence[tuple[int, int]]] | None = None,
    data_offset_sample: int = 0,
    channel_indices: Sequence[int] | None = None,
    batch_size: int = 32,
    check_cancelled: Callable[[], None] = lambda: None,
    on_batch_boundary: Callable[[], None] | None = None,
) -> tuple[list[WindowConnectivityRecord], tuple[str, ...]]:
    """Evaluate each grid window in bounded batches, reusing `compute_functional_connectivity`."""
    expected_channels = tuple(str(c) for c in channel_names)
    n_ch = len(expected_channels)
    tri_idx = np.triu_indices(n_ch, k=1)
    col_idx = np.asarray(channel_indices, dtype=np.intp) if channel_indices is not None else None
    offset = int(data_offset_sample)
    ch_bad_list: list[tuple[int, int]] = []
    if channel_bad_intervals_samples:
        for ch in expected_channels:
            ch_bad_list.extend(channel_bad_intervals_samples.get(ch.casefold(), ()))
    all_rejected = tuple(bad_intervals_samples) + tuple(ch_bad_list)

    records: list[WindowConnectivityRecord] = []
    for batch_start in range(0, len(grid.windows), max(1, int(batch_size))):
        check_cancelled()
        batch = grid.windows[batch_start:batch_start + max(1, int(batch_size))]
        for grid_idx, w_start, w_end in batch:
            check_cancelled()
            s_sec = w_start / sfreq_hz
            e_sec = w_end / sfreq_hz
            c_sec = 0.5 * (s_sec + e_sec)
            if _overlaps_any(w_start, w_end, all_rejected):
                records.append(WindowConnectivityRecord(
                    grid_idx, w_start, w_end, s_sec, e_sec, c_sec,
                    False, "REJECTED_ARTIFACT_INTERVAL", None, None, None, None,
                ))
                continue
            rel_start = w_start - offset
            rel_end = w_end - offset
            win_slice = values_v[rel_start:rel_end]
            win_v = win_slice[:, col_idx] if col_idx is not None else win_slice
            if not np.all(np.isfinite(win_v)):
                records.append(WindowConnectivityRecord(
                    grid_idx, w_start, w_end, s_sec, e_sec, c_sec,
                    False, "NON_FINITE_SAMPLES", None, None, None, None,
                ))
                continue
            try:
                res = compute_functional_connectivity(
                    win_v, sfreq_hz, expected_channels,
                    metric=metric, band=band, artifact_peak_uv=artifact_peak_uv,
                )
            except ConnectivityUnavailableError as exc:
                records.append(WindowConnectivityRecord(
                    grid_idx, w_start, w_end, s_sec, e_sec, c_sec,
                    False, exc.code, None, None, None, None,
                ))
                continue

            if tuple(res.channels) != expected_channels:
                records.append(WindowConnectivityRecord(
                    grid_idx, w_start, w_end, s_sec, e_sec, c_sec,
                    False, "CHANNEL_BASIS_MISMATCH", None, None, res.clean_epoch_count, res.epoch_count,
                ))
                continue

            upper = np.asarray(res.matrix[tri_idx], dtype=np.float64)
            records.append(WindowConnectivityRecord(
                grid_idx, w_start, w_end, s_sec, e_sec, c_sec,
                True, None, upper, float(res.mean_strength), res.clean_epoch_count, res.epoch_count,
            ))
        if on_batch_boundary is not None:
            on_batch_boundary()

    return records, expected_channels
