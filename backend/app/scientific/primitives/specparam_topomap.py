"""Quality-gated and spatially-validated 2D topomap builder for specparam exponent."""

from __future__ import annotations

import math
from typing import Callable, Mapping, Sequence

import numpy as np
from scipy.spatial import ConvexHull, QhullError

from app.scientific.primitives import canonical_channel_key
from app.services.analysis.results.topomap import TopomapService

_GRID_SIZE = 65
_HEAD_RADIUS = 1.0
MIN_TOPOMAP_CHANNELS = 4
MIN_TOPOMAP_RSQUARED = 0.70
MIN_QUADRANT_EXTENT = 0.15
MIN_HULL_AREA = 0.45


def _interpolate_exponent_grid(
    coords_xy: tuple[tuple[float, float], ...],
    exponents: tuple[float, ...],
) -> list[list[float | None]]:
    weights_norm, exact_any, exact_index, inside = TopomapService._cached_idw_geometry(
        _GRID_SIZE,
        _HEAD_RADIUS,
        coords_xy,
    )
    samples = np.asarray(exponents, dtype=np.float64)
    interpolated = weights_norm @ samples
    values_flat = np.where(exact_any, samples[exact_index], interpolated).tolist()
    return [
        [
            float(values_flat[idx]) if inside[idx] else None
            for idx in range(row * _GRID_SIZE, (row + 1) * _GRID_SIZE)
        ]
        for row in range(_GRID_SIZE)
    ]


def _unavailable_topomap(reason: str) -> dict[str, object]:
    return {
        "available": False,
        "unavailable_reason": reason,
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
) -> dict[str, object]:
    """Build 65x65 1/f exponent topomap only when channel quality and whole-scalp coverage pass."""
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
        if str(getattr(ch_res, "signal_quality", "valid")) != "valid":
            continue
        if str(getattr(ch_res, "aperiodic_quality", "valid")) != "valid":
            continue
        exponent = getattr(ch_res, "exponent", None)
        r_sq = getattr(ch_res, "r_squared", None)
        if exponent is None or not math.isfinite(float(exponent)):
            continue
        if r_sq is None or not math.isfinite(float(r_sq)) or float(r_sq) < MIN_TOPOMAP_RSQUARED:
            continue

        label = topomap_eligible_labels[channel]
        pos = map_positions.get(label) or map_positions_ci.get(label.casefold())
        xy_pair: tuple[float, float] | None = None
        if isinstance(pos, Mapping) and pos.get("status") == "available":
            x, y = pos.get("x"), pos.get("y")
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                xy_pair = (float(x), float(y))
        if xy_pair is None:
            if standard_2d is None:
                standard_2d = standard_2d_loader()
                standard_2d_ci = {str(key).strip().casefold(): value for key, value in standard_2d.items()}
            xy_pair = standard_2d_ci.get(canonical_channel_key(label).casefold()) or standard_2d_ci.get(label.casefold())
        if xy_pair is None:
            continue

        coord_key = (round(xy_pair[0], 4), round(xy_pair[1], 4))
        if coord_key in seen_coords:
            continue
        seen_coords.add(coord_key)
        points.append({"channel": channel, "x": xy_pair[0], "y": xy_pair[1], "exponent": float(exponent)})
        coords.append(xy_pair)
        values.append(float(exponent))

    if len(points) < MIN_TOPOMAP_CHANNELS:
        return _unavailable_topomap(
            f"独立高质量空间电极仅 {len(points)} 导（至少需要 {MIN_TOPOMAP_CHANNELS} 导且信号与非周期拟合均合格），暂不生成全脑地形图。"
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
        hull_area = float(hull.volume)  # In 2D scipy.spatial.ConvexHull, .volume is polygon area.
    except QhullError:
        return _unavailable_topomap("有效电极近似共线，无法形成有效的全脑空间覆盖。")

    if not math.isfinite(hull_area) or hull_area < MIN_HULL_AREA:
        return _unavailable_topomap(f"有效电极凸包覆盖面积过小 ({hull_area:.2f} < {MIN_HULL_AREA:.2f})，已禁止全脑外推。")

    grid_values = _interpolate_exponent_grid(tuple(coords), tuple(values))
    return {
        "available": True,
        "unavailable_reason": None,
        "min_exponent": float(min(values)),
        "max_exponent": float(max(values)),
        "mean_exponent": float(np.mean(values)),
        "points": points,
        "grid_width": _GRID_SIZE,
        "grid_height": _GRID_SIZE,
        "grid_values": grid_values,
    }
