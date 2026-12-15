"""Recorded/template scalp geometry gates and interpolation for envelope state patterns."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from scipy.spatial import ConvexHull, Delaunay, QhullError

from .connectivity import canonical_channel_key
from .topomap_geometry import idw_geometry

_GRID_SIZE = 65
_HEAD_RADIUS = 1.0
MIN_TOPOMAP_CHANNELS = 4
MIN_QUADRANT_EXTENT = 0.15
MIN_HULL_AREA = 0.45
MAX_INTERP_DISTANCE = 0.65


@dataclass(frozen=True)
class TopomapGeometryContext:
    available: bool
    unavailable_reason: str | None
    channels: tuple[str, ...]
    channel_indices: tuple[int, ...]
    coords: tuple[tuple[float, float], ...]
    weights_norm: np.ndarray | None
    exact_any: np.ndarray | None
    exact_index: np.ndarray | None
    valid_mask: np.ndarray | None
    spatial_coverage_ratio: float


def _unavailable_topomap(reason: str) -> dict[str, Any]:
    return {
        "available": False,
        "unavailable_reason": reason,
        "spatial_coverage_ratio": 0.0,
        "min_value": 0.0,
        "max_value": 0.0,
        "mean_value": 0.0,
        "points": [],
        "grid_width": 0,
        "grid_height": 0,
        "grid_values": [],
    }


def prepare_envelope_topomap_geometry(
    channels: Sequence[str],
    channel_labels: Mapping[str, str],
    map_positions: Mapping[str, object],
    standard_2d_loader: Callable[[], Mapping[str, tuple[float, float]]],
) -> TopomapGeometryContext:
    """Validate scalp coverage and precompute Delaunay-masked IDW geometry for cortical channels."""
    map_positions_ci = {str(k).strip().casefold(): v for k, v in map_positions.items()}
    standard_2d: Mapping[str, tuple[float, float]] | None = None
    standard_2d_ci: dict[str, tuple[float, float]] | None = None
    sel_chs: list[str] = []
    sel_idx: list[int] = []
    coords: list[tuple[float, float]] = []
    seen_coords: set[tuple[float, float]] = set()

    for idx, ch in enumerate(channels):
        label = channel_labels.get(ch, ch)
        pos = map_positions_ci.get(label.casefold())
        xy: tuple[float, float] | None = None
        if label.casefold() in map_positions_ci:
            if not isinstance(pos, Mapping) or pos.get("status") != "available" or pos.get("enabled") is False:
                continue
            x, y = pos.get("x"), pos.get("y")
            if type(x) not in (int, float) or type(y) not in (int, float):
                continue
            xy = (float(x), float(y))
        if xy is None:
            if standard_2d is None:
                standard_2d = standard_2d_loader()
                standard_2d_ci = {str(k).strip().casefold(): v for k, v in standard_2d.items()}
            xy = standard_2d_ci.get(canonical_channel_key(label).casefold()) or standard_2d_ci.get(label.casefold())
        if xy is None or not (math.isfinite(xy[0]) and math.isfinite(xy[1])) or math.hypot(xy[0], xy[1]) > _HEAD_RADIUS:
            continue
        key = (round(xy[0], 4), round(xy[1], 4))
        if key in seen_coords:
            return TopomapGeometryContext(False, "存在重复电极坐标，无法唯一生成空间地形图。", (), (), (), None, None, None, None, 0.0)
        seen_coords.add(key)
        sel_chs.append(ch)
        sel_idx.append(idx)
        coords.append(xy)

    if len(coords) < MIN_TOPOMAP_CHANNELS:
        return TopomapGeometryContext(False, f"有效空间电极仅 {len(coords)} 导（至少需要 {MIN_TOPOMAP_CHANNELS} 导），已禁用地形图。", (), (), (), None, None, None, None, 0.0)
    xs = [pt[0] for pt in coords]
    ys = [pt[1] for pt in coords]
    if not (any(x <= -MIN_QUADRANT_EXTENT for x in xs) and any(x >= MIN_QUADRANT_EXTENT for x in xs)
            and any(y <= -MIN_QUADRANT_EXTENT for y in ys) and any(y >= MIN_QUADRANT_EXTENT for y in ys)):
        return TopomapGeometryContext(False, "有效电极未同时覆盖左右半球与前后脑区，已禁止局部导联外推全脑地形图。", (), (), (), None, None, None, None, 0.0)
    try:
        hull = ConvexHull(np.asarray(coords, dtype=np.float64))
        hull_area = float(hull.volume)
        coords_arr = np.asarray(coords, dtype=np.float64)
        tri = Delaunay(coords_arr)
    except QhullError:
        return TopomapGeometryContext(False, "有效电极共线或无法稳定三角剖分，已禁用地形图。", (), (), (), None, None, None, None, 0.0)
    if not math.isfinite(hull_area) or hull_area < MIN_HULL_AREA:
        return TopomapGeometryContext(False, f"有效电极凸包覆盖面积过小 ({hull_area:.2f} < {MIN_HULL_AREA:.2f})，已禁止全脑外推。", (), (), (), None, None, None, None, 0.0)

    weights_norm, exact_any, exact_index, inside_head = idw_geometry(_GRID_SIZE, _HEAD_RADIUS, tuple(coords))
    axis = np.linspace(-_HEAD_RADIUS, _HEAD_RADIUS, _GRID_SIZE)
    gx, gy = np.meshgrid(axis, axis)
    grid_pts = np.column_stack((gx.ravel(), gy.ravel()))
    inside_hull = tri.find_simplex(grid_pts) >= 0
    nearest_dist = np.min(np.linalg.norm(grid_pts[:, None, :] - coords_arr[None, :, :], axis=2), axis=1)
    valid_mask = inside_head if (len(coords) >= 10 and hull_area >= 1.5) else (inside_head & inside_hull & (nearest_dist <= MAX_INTERP_DISTANCE))
    coverage = float(valid_mask.sum() / inside_head.sum()) if inside_head.sum() else 0.0
    if coverage <= 0.0:
        return TopomapGeometryContext(False, "无有效地形图网格点。", (), (), (), None, None, None, None, 0.0)
    return TopomapGeometryContext(True, None, tuple(sel_chs), tuple(sel_idx), tuple(coords), weights_norm, exact_any, exact_index, valid_mask, coverage)


def render_envelope_state_topomap(geom: TopomapGeometryContext, pattern_uv: Sequence[float]) -> dict[str, Any]:
    if not geom.available or geom.weights_norm is None or geom.valid_mask is None:
        return _unavailable_topomap(geom.unavailable_reason or "地形图不可用。")
    samples = np.asarray([float(pattern_uv[i]) for i in geom.channel_indices], dtype=np.float64)
    interpolated = geom.weights_norm @ samples
    values_flat = np.where(geom.exact_any, samples[geom.exact_index], interpolated)  # type: ignore[arg-type]
    grid = [
        [float(values_flat[idx]) if geom.valid_mask[idx] else None for idx in range(r * _GRID_SIZE, (r + 1) * _GRID_SIZE)]
        for r in range(_GRID_SIZE)
    ]
    points = [
        {"channel": ch, "x": xy[0], "y": xy[1], "value": float(val)}
        for ch, xy, val in zip(geom.channels, geom.coords, samples, strict=True)
    ]
    return {
        "available": True,
        "unavailable_reason": None,
        "spatial_coverage_ratio": geom.spatial_coverage_ratio,
        "min_value": float(np.min(samples)),
        "max_value": float(np.max(samples)),
        "mean_value": float(np.mean(samples)),
        "points": points,
        "grid_width": _GRID_SIZE,
        "grid_height": _GRID_SIZE,
        "grid_values": grid,
    }


