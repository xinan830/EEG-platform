"""Independent temporal filtering of finite EEG runs; samples/channels, float64 Volts."""

from collections.abc import Callable

import numpy as np
from scipy import signal

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.contracts.preprocessing import ScientificFilterSpec
from .block_filter import zero_phase_blocks


def finite_runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Return half-open runs of true samples without joining across gaps."""
    changes = np.diff(np.r_[False, mask, False].astype(np.int8))
    return [(int(s), int(e)) for s, e in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1), strict=True)]


def filter_clean_segments(
    source: np.ndarray, target: np.ndarray, sfreq: float, *, low_hz: float,
    high_hz: float, notch_hz: float | None, notch_q: float = 30.0,
    check_cancelled: Callable[[], None] = lambda: None,
    allocate: Callable = np.empty, release: Callable = lambda array: None,
) -> None:
    """Reset notch/bandpass state at each gap; short runs remain unavailable (NaN)."""
    if source.ndim != 2 or source.shape != target.shape or np.shares_memory(source, target):
        raise ValueError("CLEAN_FILTER_REQUIRES_DISTINCT_ALIGNED_ARRAYS")
    ScientificFilterSpec(low_hz, high_hz, notch_hz, notch_q).validate(sfreq)
    sos = signal.butter(int(ANALYSIS_CONTRACT["bandpass_prototype_order"]),
                        [low_hz, high_hz], btype="bandpass", fs=sfreq, output="sos")
    padlen = 3 * (2 * len(sos) + 1 - min(int((sos[:, 2] == 0).sum()), int((sos[:, 5] == 0).sum())))
    notch = signal.iirnotch(notch_hz, notch_q, fs=sfreq) if notch_hz is not None else None
    target[:] = np.nan
    for channel in range(source.shape[1]):
        check_cancelled()
        for start, end in finite_runs(np.isfinite(source[:, channel])):
            check_cancelled()
            if end - start <= max(padlen, 9 if notch else 0):
                continue
            values = source[start:end, channel:channel + 1]
            intermediate = None
            try:
                if notch:
                    intermediate = allocate(values.shape)
                    zero_phase_blocks(values, intermediate, allocate, b=notch[0], a=notch[1],
                                      release=release, check_cancelled=check_cancelled)
                    values = intermediate
                zero_phase_blocks(values, target[start:end, channel:channel + 1], allocate, sos=sos,
                                  release=release, check_cancelled=check_cancelled)
            finally:
                if intermediate is not None:
                    release(intermediate)
