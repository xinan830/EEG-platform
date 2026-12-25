"""Pure scientific EEG entropy engine: normalized Permutation Entropy & Spectral Entropy."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable, Mapping, Sequence

import antropy
import numpy as np
from scipy.signal import get_window
from scipy.spatial import ConvexHull, Delaunay, QhullError

from .connectivity import canonical_channel_key
from .topomap_geometry import idw_geometry

ENTROPY_MAP_ALGORITHM_VERSION = "entropy-complexity-v2-channel-quality"
_GRID_SIZE = 65
_HEAD_RADIUS = 1.0
_MIN_TOPOMAP_CHANNELS = 4
_MIN_QUADRANT_EXTENT = 0.15
_MIN_HULL_AREA = 0.45
_MAX_INTERP_DISTANCE = 0.65


@dataclass(frozen=True)
class EntropyMetricSummary:
    available: bool
    quality_status: str
    unavailable_reason: str | None
    valid_window_count: int
    total_window_count: int
    median: float | None = None
    q25: float | None = None
    q75: float | None = None
    iqr: float | None = None
    min_value: float | None = None
    max_value: float | None = None


@dataclass(frozen=True)
class EntropyChannelResult:
    channel: str
    permutation_entropy: EntropyMetricSummary
    spectral_entropy: EntropyMetricSummary


@dataclass(frozen=True)
class EntropyMapResult:
    algorithm_version: str
    antropy_version: str
    window_s: float
    step_s: float
    min_valid_windows: int
    perm_order: int
    perm_delay: int
    spectral_low_hz: float
    spectral_high_hz: float
    total_window_count: int
    covered_samples: int
    channels: tuple[EntropyChannelResult, ...]


def _summarize_metric(values: list[float], total_windows: int, min_valid: int, reason_if_empty: str) -> EntropyMetricSummary:
    if len(values) < min_valid:
        return EntropyMetricSummary(
            available=False,
            quality_status="insufficient_data" if total_windows >= min_valid else "insufficient_data",
            unavailable_reason=reason_if_empty if len(values) == 0 else "INSUFFICIENT_CLEAN_WINDOWS",
            valid_window_count=len(values),
            total_window_count=total_windows,
        )
    arr = np.asarray(values, dtype=np.float64)
    q25, med, q75 = np.percentile(arr, [25.0, 50.0, 75.0])
    return EntropyMetricSummary(
        available=True,
        quality_status="valid",
        unavailable_reason=None,
        valid_window_count=len(values),
        total_window_count=total_windows,
        median=round(float(med), 6),
        q25=round(float(q25), 6),
        q75=round(float(q75), 6),
        iqr=round(float(q75 - q25), 6),
        min_value=round(float(np.min(arr)), 6),
        max_value=round(float(np.max(arr)), 6),
    )


def _window_spectral_entropy(
    segment_v: np.ndarray,
    sfreq: float,
    low_hz: float,
    high_hz: float,
    check_cancelled: Callable[[], None] = lambda: None,
) -> float | None:
    """Compute normalized Shannon spectral entropy on 4 s Hann 50%-overlap Welch PSD."""
    n_samples = segment_v.size
    nperseg = min(n_samples, max(64, int(round(4.0 * sfreq))))
    step = max(1, nperseg // 2)
    if nperseg > n_samples or nperseg < 16:
        return None
    window = get_window("hann", nperseg).astype(np.float64)
    scale = 1.0 / (sfreq * float(np.sum(window ** 2)))
    freqs = np.fft.rfftfreq(nperseg, d=1.0 / sfreq)
    band_mask = (freqs >= low_hz) & (freqs <= high_hz)
    bin_count = int(np.count_nonzero(band_mask))
    if bin_count < 2:
        return None
    psd_acc = np.zeros(freqs.size, dtype=np.float64)
    seg_count = 0
    for start in range(0, n_samples - nperseg + 1, step):
        check_cancelled()
        sub = segment_v[start:start + nperseg]
        tapered = (sub - float(np.mean(sub))) * window
        fft_vals = np.fft.rfft(tapered)
        power = (np.abs(fft_vals) ** 2) * scale
        if nperseg % 2 == 0:
            power[1:-1] *= 2.0
        else:
            power[1:] *= 2.0
        psd_acc += power
        seg_count += 1
    if seg_count < 1:
        return None
    band_psd = psd_acc[band_mask] / float(seg_count)
    total_power = float(np.sum(band_psd))
    if not math.isfinite(total_power) or total_power <= 0.0:
        return None
    probs = band_psd / total_power
    nonzero = probs[probs > 0.0]
    entropy = float(-np.sum(nonzero * np.log2(nonzero)) / math.log2(float(bin_count)))
    return min(1.0, max(0.0, entropy)) if math.isfinite(entropy) else None


def compute_entropy_complexity_map(
    values_v: np.ndarray,
    sfreq: float,
    channel_names: Sequence[str],
    *,
    bad_intervals_samples: Sequence[tuple[int, int]] = (),
    channel_bad_intervals_samples: Mapping[str, Sequence[tuple[int, int]]] | None = None,
    window_s: float = 10.0,
    step_s: float = 5.0,
    min_valid_windows: int = 3,
    perm_order: int = 3,
    perm_delay: int = 1,
    spectral_low_hz: float = 1.0,
    spectral_high_hz: float = 40.0,
    check_cancelled: Callable[[], None] = lambda: None,
) -> EntropyMapResult:
    """Compute normalized PE and SE per channel over clean non-spliced 10 s / 5 s windows."""
    data = np.asarray(values_v, dtype=np.float64)
    if data.ndim != 2 or data.shape[1] != len(channel_names):
        raise ValueError("ENTROPY_INPUT_SHAPE_MISMATCH")
    n_samples, n_channels = data.shape
    rate = float(sfreq)
    win_samples = int(round(float(window_s) * rate))
    step_samples = max(1, int(round(float(step_s) * rate)))
    if win_samples < 32 or n_samples < win_samples:
        raise ValueError(f"INSUFFICIENT_DURATION: 有效分析时长不足单个 {window_s:g} 秒窗口。")

    global_bad = np.zeros(n_samples, dtype=bool)
    for start, end in bad_intervals_samples:
        s, e = max(0, int(start)), min(n_samples, int(end))
        if e > s:
            global_bad[s:e] = True

    channel_bad = {name.casefold(): intervals for name, intervals in (channel_bad_intervals_samples or {}).items()}

    window_starts = list(range(0, n_samples - win_samples + 1, step_samples))
    total_windows = len(window_starts)
    nyquist_ok = (rate / 2.0) > float(spectral_high_hz)

    channel_results: list[EntropyChannelResult] = []
    for ch_idx, ch_name in enumerate(channel_names):
        check_cancelled()
        col = data[:, ch_idx]
        bad_mask = global_bad | (~np.isfinite(col))
        for start, end in channel_bad.get(str(ch_name).casefold(), ()):
            s, e = max(0, int(start)), min(n_samples, int(end))
            if e > s:
                bad_mask[s:e] = True
        pe_vals: list[float] = []
        se_vals: list[float] = []
        saw_flat = False

        for start in window_starts:
            check_cancelled()
            end = start + win_samples
            if np.any(bad_mask[start:end]):
                continue
            seg = col[start:end]
            if float(np.ptp(seg)) <= 1e-12 or float(np.std(seg)) <= 1e-12:
                saw_flat = True
                continue
            pe = float(antropy.perm_entropy(seg, order=int(perm_order), delay=int(perm_delay), normalize=True))
            if math.isfinite(pe):
                pe_vals.append(min(1.0, max(0.0, pe)))
            if nyquist_ok:
                se = _window_spectral_entropy(
                    seg, rate, float(spectral_low_hz), float(spectral_high_hz), check_cancelled,
                )
                if se is not None:
                    se_vals.append(se)

        pe_reason = "FLAT_SIGNAL" if saw_flat and not pe_vals else "INSUFFICIENT_CLEAN_WINDOWS"
        pe_summary = _summarize_metric(pe_vals, total_windows, min_valid_windows, pe_reason)

        if not nyquist_ok:
            se_summary = EntropyMetricSummary(
                available=False,
                quality_status="unavailable",
                unavailable_reason="NYQUIST_BELOW_SPECTRAL_BAND",
                valid_window_count=0,
                total_window_count=total_windows,
            )
        else:
            se_reason = "FLAT_SIGNAL" if saw_flat and not se_vals else "INSUFFICIENT_CLEAN_WINDOWS"
            se_summary = _summarize_metric(se_vals, total_windows, min_valid_windows, se_reason)

        channel_results.append(
            EntropyChannelResult(
                channel=str(ch_name),
                permutation_entropy=pe_summary,
                spectral_entropy=se_summary,
            )
        )

    return EntropyMapResult(
        algorithm_version=ENTROPY_MAP_ALGORITHM_VERSION,
        antropy_version=str(getattr(antropy, "__version__", "unknown")),
        window_s=float(window_s),
        step_s=float(step_s),
        min_valid_windows=int(min_valid_windows),
        perm_order=int(perm_order),
        perm_delay=int(perm_delay),
        spectral_low_hz=float(spectral_low_hz),
        spectral_high_hz=float(spectral_high_hz),
        total_window_count=total_windows,
        covered_samples=window_starts[-1] + win_samples,
        channels=tuple(channel_results),
    )


def build_entropy_topomap(
    channel_results: Sequence[EntropyChannelResult],
    metric_key: str,
    topomap_eligible_labels: Mapping[str, str],
    map_positions: Mapping[str, object],
    standard_2d_loader: Callable[[], Mapping[str, tuple[float, float]]],
) -> dict[str, object]:
    """Build cortical-only 65x65 2D topomap for normalized PE or SE median values."""
    def _unavail(reason: str) -> dict[str, object]:
        return {
            "metric": metric_key,
            "available": False,
            "unavailable_reason": reason,
            "spatial_coverage_ratio": None,
            "min_value": None,
            "max_value": None,
            "mean_value": None,
            "points": [],
            "grid_width": 0,
            "grid_height": 0,
            "grid_values": [],
        }

    map_ci = {str(k).strip().casefold(): v for k, v in map_positions.items()}
    std_ci: dict[str, tuple[float, float]] | None = None
    points: list[dict[str, object]] = []
    coords: list[tuple[float, float]] = []
    values: list[float] = []
    seen: set[tuple[float, float]] = set()

    for ch_res in channel_results:
        if ch_res.channel not in topomap_eligible_labels:
            continue
        summary = ch_res.permutation_entropy if metric_key == "permutation_entropy" else ch_res.spectral_entropy
        if not summary.available or summary.median is None or not math.isfinite(summary.median):
            continue
        label = topomap_eligible_labels[ch_res.channel]
        xy: tuple[float, float] | None = None
        if label.casefold() in map_ci:
            pos = map_ci[label.casefold()]
            if not isinstance(pos, Mapping) or pos.get("status") != "available" or pos.get("enabled") is False:
                continue
            x, y = pos.get("x"), pos.get("y")
            if type(x) in (int, float) and type(y) in (int, float):
                xy = (float(x), float(y))
        if xy is None:
            if std_ci is None:
                std_ci = {str(k).strip().casefold(): v for k, v in standard_2d_loader().items()}
            xy = std_ci.get(canonical_channel_key(label).casefold()) or std_ci.get(label.casefold())
        if xy is None or not (math.isfinite(xy[0]) and math.isfinite(xy[1])) or math.hypot(xy[0], xy[1]) > _HEAD_RADIUS:
            continue
        key = (round(xy[0], 4), round(xy[1], 4))
        if key in seen:
            return _unavail("存在重复电极坐标，无法唯一确定空间熵值。")
        seen.add(key)
        points.append({"channel": ch_res.channel, "x": xy[0], "y": xy[1], "value": float(summary.median)})
        coords.append(xy)
        values.append(float(summary.median))

    if len(points) < _MIN_TOPOMAP_CHANNELS:
        return _unavail(f"有效皮层空间电极仅 {len(points)} 导（至少需要 {_MIN_TOPOMAP_CHANNELS} 导），暂不生成全脑地形图。")
    xs, ys = [p[0] for p in coords], [p[1] for p in coords]
    if not (any(x <= -_MIN_QUADRANT_EXTENT for x in xs) and any(x >= _MIN_QUADRANT_EXTENT for x in xs)
            and any(y <= -_MIN_QUADRANT_EXTENT for y in ys) and any(y >= _MIN_QUADRANT_EXTENT for y in ys)):
        return _unavail("有效电极未同时覆盖左右半球与前后脑区，已禁止局部导联外推全脑地形图。")
    try:
        hull_area = float(ConvexHull(np.asarray(coords, dtype=np.float64)).volume)
    except QhullError:
        return _unavail("有效电极近似共线，无法形成有效空间覆盖。")
    if not math.isfinite(hull_area) or hull_area < _MIN_HULL_AREA:
        return _unavail(f"有效电极凸包覆盖面积过小 ({hull_area:.2f} < {_MIN_HULL_AREA:.2f})，已禁止全脑外推。")

    coords_tuple = tuple(coords)
    weights_norm, exact_any, exact_index, inside_head = idw_geometry(_GRID_SIZE, _HEAD_RADIUS, coords_tuple)
    samples = np.asarray(values, dtype=np.float64)
    values_flat = np.where(exact_any, samples[exact_index], weights_norm @ samples)
    axis = np.linspace(-_HEAD_RADIUS, _HEAD_RADIUS, _GRID_SIZE)
    gx, gy = np.meshgrid(axis, axis)
    grid_pts = np.column_stack((gx.ravel(), gy.ravel()))
    coords_arr = np.asarray(coords_tuple, dtype=np.float64)
    if len(coords_tuple) >= 10 and hull_area >= 1.5:
        valid_mask = inside_head
    else:
        inside_hull = Delaunay(coords_arr).find_simplex(grid_pts) >= 0
        nearest = np.min(np.linalg.norm(grid_pts[:, None, :] - coords_arr[None, :, :], axis=2), axis=1)
        valid_mask = inside_head & inside_hull & (nearest <= _MAX_INTERP_DISTANCE)
    grid = [
        [float(values_flat[i]) if valid_mask[i] else None for i in range(r * _GRID_SIZE, (r + 1) * _GRID_SIZE)]
        for r in range(_GRID_SIZE)
    ]
    cov = float(valid_mask.sum() / inside_head.sum())
    return {
        "metric": metric_key,
        "available": True,
        "unavailable_reason": None,
        "spatial_coverage_ratio": cov,
        "min_value": float(min(values)),
        "max_value": float(max(values)),
        "mean_value": float(np.mean(values)),
        "points": points,
        "grid_width": _GRID_SIZE,
        "grid_height": _GRID_SIZE,
        "grid_values": grid,
    }
