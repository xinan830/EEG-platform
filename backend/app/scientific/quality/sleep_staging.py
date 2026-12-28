"""Advisory amplitude screen for the source samples consumed by sleep staging."""

import math

import numpy as np

# shortcut: 3 µV flags suspiciously low inputs for review; replace only with a validated quality rule.
LOW_INPUT_STD_UV = 3.0


def inspect_sleep_inputs(signals_v, rate, count, seconds, names):
    """Flag sustained plateaus. A flat epoch cannot be classified or silently spliced out."""
    boundaries = [math.ceil(i * seconds * rate) for i in range(count + 1)]
    std = []
    flags = []
    for index, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
        block = signals_v[start:end]
        std.append(block.std(axis=0))
        notes = []
        for col, name in enumerate(names):
            changes = np.flatnonzero(np.diff(block[:, col])) + 1
            if not changes.size:
                raise ValueError(f"{name} 第 {index + 1} 个 30 秒窗整段平直。请检查信号或重新选择通道。")
            if np.diff(np.r_[0, changes, len(block)]).max() >= rate:
                notes.append(f"{name} 连续恒值 ≥1 秒")
        flags.append(notes)
    return dict(zip(names, np.median(std, axis=0) * 1e6, strict=True)), flags
