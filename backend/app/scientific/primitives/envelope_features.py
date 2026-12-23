"""Shared pure-NumPy/SciPy band-limited Hilbert envelope extractor for Phase 6A CAP and 6B HMM."""

from __future__ import annotations

from dataclasses import dataclass
from contextlib import nullcontext
import math
from typing import Callable, ContextManager, Mapping, Sequence

import numpy as np
from scipy import signal

from app.core.recording_time import floor_sample, sample_coordinate
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.primitives.connectivity import BAND_RANGES_HZ
from app.scientific.primitives.gap_filter import finite_runs

ENVELOPE_CAP_ALGORITHM_VERSION = "exploratory-envelope-cap-v1"
MAX_ENVELOPE_BINS = 100_000
MIN_ENVELOPE_CHANNELS = 3


class EnvelopeCapUnavailableError(ValueError):
    """Raised when envelope CAP or downstream sequence extraction cannot produce valid states."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class EnvelopeBinGridSpec:
    sfreq_hz: float
    start_sample: int
    end_sample: int
    bin_samples: int
    bins: tuple[tuple[int, int, int], ...]  # (grid_index, bin_start, bin_end)

    @property
    def effective_bin_s(self) -> float:
        return self.bin_samples / self.sfreq_hz


@dataclass(frozen=True)
class EnvelopeBinRecord:
    grid_index: int
    start_sample: int
    end_sample: int
    start_s: float
    end_s: float
    center_s: float
    available: bool
    unavailable_reason: str | None
    gfp_uv: float | None


@dataclass(frozen=True)
class EnvelopeFeatureSet:
    channels: tuple[str, ...]
    bins: list[EnvelopeBinRecord]
    bin_features_uv: np.ndarray  # (n_bins, n_channels), NaN on unavailable bins
    valid_runs: tuple[tuple[int, int], ...]  # half-open bin index ranges of contiguous valid bins
    edge_trim_samples: int
    edge_trim_s: float


def validate_envelope_band_and_filter(
    band: str,
    sfreq_hz: float,
    prep_low_hz: float,
    prep_high_hz: float,
) -> tuple[float, float, int, float]:
    """Validate band/Nyquist/filter compatibility and return (low, high, trim_samples, trim_s)."""
    if band not in BAND_RANGES_HZ:
        raise ValueError(f"不支持的频段: {band}")
    if not math.isfinite(sfreq_hz) or sfreq_hz <= 0.0:
        raise ValueError("采样率必须为正数。")
    low_hz, high_hz = BAND_RANGES_HZ[band]
    if high_hz >= float(sfreq_hz) * 0.5:
        raise EnvelopeCapUnavailableError(
            "BAND_EXCEEDS_NYQUIST",
            f"目标频段上限 {high_hz:g} Hz 超出奈奎斯特频率 {sfreq_hz * 0.5:g} Hz。",
        )
    if float(prep_low_hz) > low_hz + 1e-9 or float(prep_high_hz) < high_hz - 1e-9:
        raise EnvelopeCapUnavailableError(
            "FILTER_BAND_INCOMPATIBLE",
            f"预处理滤波通带 [{prep_low_hz:g}, {prep_high_hz:g}] Hz 未覆盖目标频段 [{low_hz:g}, {high_hz:g}] Hz。",
        )
    trim_s = max(0.5, 3.0 / low_hz)
    trim_samples = int(math.ceil(trim_s * float(sfreq_hz)))
    return low_hz, high_hz, trim_samples, float(trim_samples / float(sfreq_hz))


def generate_envelope_bin_grid(
    *,
    start_s: float,
    end_s: float | None,
    total_samples: int,
    sfreq_hz: float,
    envelope_bin_ms: float,
) -> EnvelopeBinGridSpec:
    """Build non-overlapping integer-sample bin grid inside [start_s, end_s]; omit partial tail."""
    if not math.isfinite(sfreq_hz) or sfreq_hz <= 0.0:
        raise ValueError("采样率必须为正数。")
    if not math.isfinite(start_s) or (end_s is not None and not math.isfinite(end_s)):
        raise ValueError("start_s 和 end_s 必须为有限数值。")
    if not math.isfinite(envelope_bin_ms) or envelope_bin_ms <= 0.0:
        raise ValueError("envelope_bin_ms 必须为正有限数值。")

    req_start = max(0, math.ceil(sample_coordinate(float(start_s), sfreq_hz)))
    req_end = total_samples if end_s is None else min(total_samples, floor_sample(float(end_s), sfreq_hz))
    bin_n = max(1, int(round(float(envelope_bin_ms) * 1e-3 * sfreq_hz)))
    n_bins = (req_end - req_start) // bin_n if req_end > req_start else 0
    if n_bins < 1:
        raise EnvelopeCapUnavailableError("INSUFFICIENT_BIN_DURATION", "请求区间不足一个完整包络时间分箱。")
    if n_bins > MAX_ENVELOPE_BINS:
        raise EnvelopeCapUnavailableError(
            "MAX_BINS_EXCEEDED",
            f"包络分箱数量 ({n_bins}) 超过上限 ({MAX_ENVELOPE_BINS})，请缩短区间或增大分箱时长。",
        )
    bins = tuple((i, req_start + i * bin_n, req_start + (i + 1) * bin_n) for i in range(n_bins))
    return EnvelopeBinGridSpec(
        sfreq_hz=float(sfreq_hz),
        start_sample=req_start,
        end_sample=req_end,
        bin_samples=bin_n,
        bins=bins,
    )


def extract_band_envelope_bins(
    interval_v: np.ndarray,
    sfreq_hz: float,
    channel_names: Sequence[str],
    grid: EnvelopeBinGridSpec,
    *,
    band: str = "alpha",
    prep_low_hz: float = 1.0,
    prep_high_hz: float = 50.0,
    bad_intervals_samples: Sequence[tuple[int, int]] = (),
    channel_bad_intervals_samples: Mapping[str, Sequence[tuple[int, int]]] | None = None,
    data_offset_sample: int = 0,
    channel_indices: Sequence[int] | None = None,
    check_cancelled: Callable[[], None] = lambda: None,
    batch_chunk_lease: Callable[[], ContextManager[object]] = nullcontext,
) -> EnvelopeFeatureSet:
    """Extract band-limited Hilbert envelopes per contiguous clean run with edge trimming."""
    expected_channels = tuple(str(c) for c in channel_names)
    n_ch = len(expected_channels)
    if n_ch < MIN_ENVELOPE_CHANNELS:
        raise EnvelopeCapUnavailableError(
            "INSUFFICIENT_CORTICAL_CHANNELS",
            f"包络共激活模式至少需要 {MIN_ENVELOPE_CHANNELS} 个有效皮层通道。",
        )
    low_hz, high_hz, trim_n, trim_s = validate_envelope_band_and_filter(band, sfreq_hz, prep_low_hz, prep_high_hz)

    col_idx = np.asarray(channel_indices, dtype=np.intp) if channel_indices is not None else None
    offset = int(data_offset_sample)
    rel_start = grid.start_sample - offset
    rel_end = grid.end_sample - offset
    view = interval_v[rel_start:rel_end]
    data_v = np.asarray(view[:, col_idx] if col_idx is not None else view, dtype=np.float64)
    n_samples = data_v.shape[0]

    finite_mask = np.all(np.isfinite(data_v), axis=1)
    rejected_mask = np.zeros(n_samples, dtype=bool)
    all_rejected: list[tuple[int, int]] = list(bad_intervals_samples)
    if channel_bad_intervals_samples:
        for ch in expected_channels:
            all_rejected.extend(channel_bad_intervals_samples.get(ch.casefold(), ()))
    for abs_s, abs_e in all_rejected:
        rs = max(0, int(abs_s) - grid.start_sample)
        re = min(n_samples, int(abs_e) - grid.start_sample)
        if re > rs:
            rejected_mask[rs:re] = True

    clean_mask = finite_mask & ~rejected_mask
    sos = signal.butter(
        int(ANALYSIS_CONTRACT["bandpass_prototype_order"]),
        [low_hz, high_hz],
        btype="bandpass",
        fs=float(sfreq_hz),
        output="sos",
    )
    padlen = 3 * (2 * len(sos) + 1 - min(int((sos[:, 2] == 0).sum()), int((sos[:, 5] == 0).sum())))
    min_run_len = max(padlen + 1, 2 * trim_n + 1)

    env_uv = np.full((n_samples, n_ch), np.nan, dtype=np.float64)
    short_mask = np.zeros(n_samples, dtype=bool)
    trimmed_mask = np.zeros(n_samples, dtype=bool)

    for rs, re in finite_runs(clean_mask):
        check_cancelled()
        if re - rs < min_run_len:
            short_mask[rs:re] = True
            continue
        seg = data_v[rs:re, :]
        with batch_chunk_lease():
            check_cancelled()
            filtered = signal.sosfiltfilt(sos, seg, axis=0)
            check_cancelled()
        with batch_chunk_lease():
            check_cancelled()
            analytic = signal.hilbert(filtered, axis=0)
            amp_uv = np.abs(analytic) * 1e6
            check_cancelled()
        i0 = rs + trim_n
        i1 = re - trim_n
        trimmed_mask[rs:i0] = True
        trimmed_mask[i1:re] = True
        env_uv[i0:i1, :] = amp_uv[trim_n:(re - rs - trim_n), :]

    n_bins = len(grid.bins)
    bin_features_uv = np.full((n_bins, n_ch), np.nan, dtype=np.float64)
    records: list[EnvelopeBinRecord] = []
    valid_bin_mask = np.zeros(n_bins, dtype=bool)

    for grid_idx, w_start, w_end in grid.bins:
        if grid_idx % 512 == 0:
            check_cancelled()
        s_sec = w_start / sfreq_hz
        e_sec = w_end / sfreq_hz
        c_sec = 0.5 * (s_sec + e_sec)
        b_s = w_start - grid.start_sample
        b_e = w_end - grid.start_sample
        if np.any(rejected_mask[b_s:b_e]):
            reason = "REJECTED_ARTIFACT_INTERVAL"
        elif not np.all(finite_mask[b_s:b_e]):
            reason = "NON_FINITE_SAMPLES"
        elif np.any(short_mask[b_s:b_e]):
            reason = "SEGMENT_TOO_SHORT_FOR_BAND"
        elif np.any(trimmed_mask[b_s:b_e]):
            reason = "EDGE_TRIMMED"
        else:
            reason = None

        if reason is not None:
            records.append(EnvelopeBinRecord(grid_idx, w_start, w_end, s_sec, e_sec, c_sec, False, reason, None))
            continue

        mean_vec = np.mean(env_uv[b_s:b_e, :], axis=0)
        if not np.all(np.isfinite(mean_vec)):
            records.append(EnvelopeBinRecord(grid_idx, w_start, w_end, s_sec, e_sec, c_sec, False, "NON_FINITE_SAMPLES", None))
            continue
        bin_features_uv[grid_idx, :] = mean_vec
        gfp = float(np.std(mean_vec))
        valid_bin_mask[grid_idx] = True
        records.append(EnvelopeBinRecord(grid_idx, w_start, w_end, s_sec, e_sec, c_sec, True, None, gfp))

    valid_runs = tuple(finite_runs(valid_bin_mask))
    return EnvelopeFeatureSet(
        channels=expected_channels,
        bins=records,
        bin_features_uv=bin_features_uv,
        valid_runs=valid_runs,
        edge_trim_samples=trim_n,
        edge_trim_s=trim_s,
    )
