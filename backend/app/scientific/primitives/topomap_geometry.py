"""Shared normalized scalp geometry for inverse distance weighting."""

import numpy as np


def idw_geometry(
    grid_size: int,
    head_radius: float,
    coords_key: tuple[tuple[float, float], ...],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Project normalized 2-D sites onto a square grid, preserving exact measurements."""
    axis = np.linspace(-head_radius, head_radius, grid_size)
    locations = np.asarray(coords_key, dtype=float)
    grid_x, grid_y = np.meshgrid(axis, axis)
    grid_points = np.column_stack((grid_x.ravel(), grid_y.ravel()))
    distances = np.linalg.norm(grid_points[:, None, :] - locations[None, :, :], axis=2)
    exact = distances < 1e-12
    weights = 1 / np.maximum(distances, 1e-12) ** 2
    weights_norm = weights / weights.sum(axis=1, keepdims=True)
    exact_any = exact.any(axis=1)
    exact_index = np.argmax(exact, axis=1)
    inside = np.hypot(grid_points[:, 0], grid_points[:, 1]) <= head_radius
    return weights_norm, exact_any, exact_index, inside
