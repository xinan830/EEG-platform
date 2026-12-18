"""Reviewed MNI152 to native scanner RAS landmark fit in millimetres."""

from __future__ import annotations

import numpy as np

TEMPLATE_SHA256 = "dbbd4542823c1e2b12265c9b7e3cf959ee02ff7829bbf05cdcfbecc0013a00fa"


def fit_registration(pairs: list[list[float]], checkpoints: list[list[float]]) -> tuple[np.ndarray, float]:
    """Fit a full affine, rejecting reflections, near-planar samples and large residuals."""
    def unpack(rows: list[list[float]], minimum: int) -> tuple[np.ndarray, np.ndarray]:
        data = np.asarray(rows, dtype=np.float64)
        if data.ndim != 2 or data.shape[1] != 6 or not minimum <= len(data) <= 128:
            raise ValueError(f"每组至少需要 {minimum} 对三维标志点。")
        if not np.isfinite(data).all() or np.abs(data).max() > 1000:
            raise ValueError("标志点坐标无效（RAS mm）。")
        return data[:, :3], data[:, 3:]

    src, dst = unpack(pairs, 6)
    test, expected = unpack(checkpoints, 3)
    for points in (np.vstack((src, test)), np.vstack((dst, expected))):
        distances = np.linalg.norm(points[:, None] - points[None, :], axis=-1)
        np.fill_diagonal(distances, np.inf)
        if distances.min() < 5:
            raise ValueError("检查点和拟合点必须独立，点间距至少 5 mm。")
    if np.linalg.svd(src - src.mean(0), compute_uv=False)[-1] < 15:
        raise ValueError("标志点分布不足，需覆盖三个方向。")
    affine = np.eye(4)
    affine[:3] = np.linalg.lstsq(np.column_stack((src, np.ones(len(src)))), dst, rcond=None)[0].T
    linear = affine[:3, :3]
    scales = np.linalg.svd(linear, compute_uv=False)
    if np.linalg.det(linear) <= 0 or scales.min() < 0.65 or scales.max() > 1.5:
        raise ValueError("检测到镜像或不合理的尺度。")
    residual = np.linalg.norm(
        np.vstack((src, test)) @ linear.T + affine[:3, 3] - np.vstack((dst, expected)), axis=1
    )
    if residual.max() > 5:
        raise ValueError("标志点最大误差超过 5 mm，拒绝映射。")
    return affine, float(residual.max())
