"""Shared window-to-segment layout for batched Welch estimators."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def build_welch_window_segments(
    values: np.ndarray,
    frame_bounds: Sequence[tuple[int, int]],
    segment_samples: int,
    step_samples: int,
    *,
    policy_name: str,
) -> tuple[list[list[int]], list[int], dict[int, int], np.ndarray]:
    """Expand windows into unique Welch segments, sharing overlap across windows."""
    n_samples = values.shape[0]
    window_starts: list[list[int]] = []
    unique_start_set: set[int] = set()
    for start_sample, end_sample in frame_bounds:
        if (
            start_sample < 0
            or end_sample > n_samples
            or end_sample - start_sample < segment_samples
        ):
            raise ValueError(f"{policy_name} requires at least one complete Welch segment")
        starts = list(range(start_sample, end_sample - segment_samples + 1, step_samples))
        window_starts.append(starts)
        unique_start_set.update(starts)

    unique_starts = sorted(unique_start_set)
    start_to_idx = {pos: idx for idx, pos in enumerate(unique_starts)}
    if len(unique_starts) >= 2:
        stride = unique_starts[1] - unique_starts[0]
        uniform = stride > 0 and all(
            unique_starts[index] - unique_starts[index - 1] == stride
            for index in range(1, len(unique_starts))
        )
    else:
        uniform = False

    if uniform:
        span = values[unique_starts[0]:unique_starts[-1] + segment_samples]
        segments = np.swapaxes(
            np.lib.stride_tricks.sliding_window_view(span, segment_samples, axis=0)[::stride],
            1,
            2,
        )
    else:
        segments = np.stack(
            [values[pos:pos + segment_samples] for pos in unique_starts],
            axis=0,
        )
    return window_starts, unique_starts, start_to_idx, segments
