"""Quality-gated and Delaunay-masked 2D topomap builder for specparam exponent."""

from __future__ import annotations

import math
from typing import Callable, Mapping, Sequence

import numpy as np
from scipy.spatial import ConvexHull, Delaunay, QhullError

from .connectivity import canonical_channel_key
from .specparam_quality import DEFAULT_QUALITY_THRESHOLDS
from .topomap_geometry import idw_geometry

_GRID_SIZE = 65
_HEAD_RADIUS = 1.0
MIN_TOPOMAP_CHANNELS = 4
MIN_QUADRANT_EXTENT = 0.15
MIN_HULL_AREA = 0.45
MAX_INTERP_DISTANCE = 0.65


def _interpolate_masked_exponent_grid(
    coords_xy: tuple[tuple[float, float], ...],
    exponents: tuple[float, ...],
    *,
    hull_area: float = 0.0,
) -> tuple[list[list[float | None]], float]:
    """Interpolate exponent inside head circle with Delaunay hull masking for sparse montages."""
    weights_norm, exact_any, exact_index, inside_head = idw_geometry(
        _GRID_SIZE,
        _HEAD_RADIUS,
        coords_xy,
    )
    samples = np.asarray(exponents, dtype=np.float64)
    interpolated = weights_norm @ samples
    values_flat = np.where(exact_any, samples[exact_index], interpolated)

    axis = np.linspace(-_HEAD_RADIUS, _HEAD_RADIUS, _GRID_SIZE)
    grid_x, grid_y = np.meshgrid(axis, axis)
    grid_points = np.column_stack((grid_x.ravel(), grid_y.ravel()))
    coords_arr = np.asarray(coords_xy, dtype=np.float64)

    tri = Delaunay(coords_arr)
    inside_hull = tri.find_simplex(grid_points) >= 0
    distances = np.linalg.norm(grid_points[:, None, :] - coords_arr[None, :, :], axis=2)
    nearest_distance = np.min(distances, axis=1)
    # Full-scalp montages (>=10 channels covering >=1.5 hull area and passing 4-quadrant
    # coverage) fill the entire circular head edge-to-edge (matching MNE extrapolate='head'),
    # while sparse/partial montages keep strict Delaunay convex-hull masking.
    if len(coords_xy) >= 10 and hull_area >= 1.5:
        valid_mask = inside_head
    else:
        valid_mask = inside_head & inside_hull & (nearest_distance <= MAX_INTERP_DISTANCE)

    grid = [
        [
            float(values_flat[idx]) if valid_mask[idx] else None
            for idx in range(row * _GRID_SIZE, (row + 1) * _GRID_SIZE)
        ]
        for row in range(_GRID_SIZE)
    ]
    return grid, float(valid_mask.sum() / inside_head.sum())


def _unavailable_topomap(reason: str) -> dict[str, object]:
    return {
        "available": False,
        "unavailable_reason": reason,
        "spatial_coverage_ratio": 0.0,
        "min_exponent": 0.0,
        "max_exponent": 0.0,
        "mean_exponent": 0.0,
        "points": [],
        "grid_width": 0,
        "grid_height": 0,
        "grid_values": [],
    }


def build_exponent_topomap(
    channel_results: Sequence[object],
    topomap_eligible_labels: Mapping[str, str],
    map_positions: Mapping[str, object],
    standard_2d_loader: Callable[[], Mapping[str, tuple[float, float]]],
    *,
    effective_duration_s: float = 30.0,
    min_duration_s: float = DEFAULT_QUALITY_THRESHOLDS.exploratory_max_duration_s,
) -> dict[str, object]:
    """Build Delaunay-masked 65x65 exponent topomap when quality and scalp coverage pass."""
    if effective_duration_s < min_duration_s:
        return _unavailable_topomap(f"有效数据时长不足 {min_duration_s:g} 秒，探索性短窗禁用指数地形图。")

    map_positions_ci = {str(k).strip().casefold(): v for k, v in map_positions.items()}
    standard_2d: Mapping[str, tuple[float, float]] | None = None
    standard_2d_ci: dict[str, tuple[float, float]] | None = None

    points: list[dict[str, object]] = []
    coords: list[tuple[float, float]] = []
    values: list[float] = []
    seen_coords: set[tuple[float, float]] = set()

    for ch_res in channel_results:
        channel = str(getattr(ch_res, "channel"))
        if channel not in topomap_eligible_labels:
            continue
        if not bool(getattr(ch_res, "success", False)):
            continue
        signal = getattr(ch_res, "signal_quality", "unknown")
        flags = getattr(ch_res, "quality_flags", ())
        short_only = signal == "low_confidence" and "short_window" in flags and "high_bad_sample_ratio" not in flags
        if signal != "valid" and not short_only:
            continue
        aperiodic = str(getattr(ch_res, "aperiodic_quality", "unknown"))
        r_sq = getattr(ch_res, "r_squared", None)
        r_sq_ok = r_sq is None or (math.isfinite(float(r_sq)) and float(r_sq) >= 0.70)
        aperiodic_low_ok = (
            aperiodic == "low_confidence"
            and r_sq_ok
            and "knee_out_of_range" not in flags
        )
        if aperiodic != "valid" and not aperiodic_low_ok:
            continue
        exponent = getattr(ch_res, "exponent", None)
        if exponent is None or not math.isfinite(float(exponent)):
            continue

        label = topomap_eligible_labels[channel]
        pos = map_positions_ci.get(label.casefold())
        xy_pair: tuple[float, float] | None = None
        if label.casefold() in map_positions_ci:
            if not isinstance(pos, Mapping) or pos.get("status") != "available" or pos.get("enabled") is False:
                continue
            x, y = pos.get("x"), pos.get("y")
            if type(x) not in (int, float) or type(y) not in (int, float):
                continue
            xy_pair = (float(x), float(y))
        if xy_pair is None:
            if standard_2d is None:
                standard_2d = standard_2d_loader()
                standard_2d_ci = {str(key).strip().casefold(): value for key, value in standard_2d.items()}
            xy_pair = standard_2d_ci.get(canonical_channel_key(label).casefold()) or standard_2d_ci.get(label.casefold())
        if xy_pair is None or not (math.isfinite(xy_pair[0]) and math.isfinite(xy_pair[1])):
            continue
        if math.hypot(xy_pair[0], xy_pair[1]) > _HEAD_RADIUS:
            continue

        coord_key = (round(xy_pair[0], 4), round(xy_pair[1], 4))
        if coord_key in seen_coords:
            return _unavailable_topomap("存在重复电极坐标，无法唯一确定空间指数。")
        seen_coords.add(coord_key)
        points.append({"channel": channel, "x": xy_pair[0], "y": xy_pair[1], "exponent": float(exponent)})
        coords.append(xy_pair)
        values.append(float(exponent))

    if len(points) < MIN_TOPOMAP_CHANNELS:
        return _unavailable_topomap(
            f"独立高质量空间电极仅 {len(points)} 导（至少需要 {MIN_TOPOMAP_CHANNELS} 导且非周期拟合合格），暂不生成全脑地形图。"
        )

    xs = [pt[0] for pt in coords]
    ys = [pt[1] for pt in coords]
    has_left = any(x <= -MIN_QUADRANT_EXTENT for x in xs)
    has_right = any(x >= MIN_QUADRANT_EXTENT for x in xs)
    has_anterior = any(y <= -MIN_QUADRANT_EXTENT for y in ys)
    has_posterior = any(y >= MIN_QUADRANT_EXTENT for y in ys)
    if not (has_left and has_right and has_anterior and has_posterior):
        return _unavailable_topomap("有效电极未同时覆盖左右半球与前后脑区，已禁止局部导联外推全脑地形图。")

    try:
        hull = ConvexHull(np.asarray(coords, dtype=np.float64))
        hull_area = float(hull.volume)
    except QhullError:
        return _unavailable_topomap("有效电极近似共线，无法形成有效的空间覆盖。")

    if not math.isfinite(hull_area) or hull_area < MIN_HULL_AREA:
        return _unavailable_topomap(f"有效电极凸包覆盖面积过小 ({hull_area:.2f} < {MIN_HULL_AREA:.2f})，已禁止全脑外推。")

    try:
        grid_values, coverage_ratio = _interpolate_masked_exponent_grid(
            tuple(coords), tuple(values), hull_area=hull_area
        )
    except QhullError:
        return _unavailable_topomap("有效电极无法稳定三角剖分。")
    if not coverage_ratio:
        return _unavailable_topomap("无有效网格点。")
    return {
        "available": True,
        "unavailable_reason": None,
        "spatial_coverage_ratio": coverage_ratio,
        "min_exponent": float(min(values)),
        "max_exponent": float(max(values)),
        "mean_exponent": float(np.mean(values)),
        "points": points,
        "grid_width": _GRID_SIZE,
        "grid_height": _GRID_SIZE,
        "grid_values": grid_values,
    }
