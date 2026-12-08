"""Advisory amplitude screen for the source samples consumed by sleep staging."""

import math

import numpy as np

# shortcut: 3 µV flags suspiciously low inputs for review; replace only with a validated quality rule.
LOW_INPUT_STD_UV = 3.0


def low_sleep_input_amplitudes(
    signals_v: np.ndarray, sfreq_hz: float, epoch_count: int, epoch_duration_s: float, *, has_eog: bool
) -> dict[str, float]:
    """Return roles whose median within-epoch standard deviation is below the advisory threshold."""
    roles = ("EEG", "EOG") if has_eog else ("EEG",)
    samples = signals_v[:, :len(roles)]
    boundaries = [math.ceil(i * epoch_duration_s * sfreq_hz) for i in range(epoch_count + 1)]
    epoch_std = [samples[start:end].std(axis=0) for start, end in zip(boundaries, boundaries[1:])]
    median_uv = np.median(epoch_std, axis=0) * 1e6
    return {role: float(value) for role, value in zip(roles, median_uv, strict=True) if value < LOW_INPUT_STD_UV}
