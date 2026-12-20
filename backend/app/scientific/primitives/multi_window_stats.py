"""Pure statistical primitives for equal-length non-overlapping multi-window EEG comparison (G3)."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence

import numpy as np

MULTI_WINDOW_STATS_VERSION = "multi-window-stats-v1"


@dataclass(frozen=True)
class ConditionWindowSummary:
    """Summary statistics over valid windows of a single condition."""

    n_valid: int
    n_excluded: int
    total_valid_duration_s: float
    mean: float | None
    median: float | None
    sample_std: float | None
    cv: float | None
    cv_unavailable_reason: str | None
    trend_only: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConditionComparisonDelta:
    """Condition-level or explicitly paired window delta (B - A)."""

    mode: str  # "condition_mean" | "paired_windows"
    status: str  # "comparable" | "warning" | "blocked"
    delta_mean: float | None
    delta_median: float | None
    delta_sample_std: float | None
    n_pairs: int
    unit: str
    reasons: tuple[str, ...] = ()


def check_windows_non_overlapping(intervals_s: Sequence[tuple[float, float]], *, tol: float = 1e-6) -> bool:
    """Return True if all [start_s, end_s) intervals are pairwise non-overlapping."""
    ordered = sorted((float(s), float(e)) for s, e in intervals_s if math.isfinite(s) and math.isfinite(e) and e > s)
    for prev, curr in zip(ordered, ordered[1:]):
        if curr[0] < prev[1] - tol:
            return False
    return True


def summarize_condition_windows(
    values: Sequence[float | None],
    valid_durations_s: Sequence[float],
    *,
    intervals_s: Sequence[tuple[float, float]] = (),
    ratio_scale: bool = False,
    min_positive_mean: float | None = None,
) -> ConditionWindowSummary:
    """Aggregate equal-weight valid windows with strict sample-std (ddof=1) and CV guards."""
    if len(values) != len(valid_durations_s):
        raise ValueError("values and valid_durations_s must have equal length.")

    valid_vals: list[float] = []
    valid_durs: list[float] = []
    excluded = 0
    for val, dur in zip(values, valid_durations_s):
        if val is None or not math.isfinite(float(val)) or not math.isfinite(float(dur)) or float(dur) <= 0.0:
            excluded += 1
            continue
        valid_vals.append(float(val))
        valid_durs.append(float(dur))

    warnings: list[str] = []
    overlapping = bool(intervals_s and not check_windows_non_overlapping(intervals_s))
    if overlapping:
        warnings.append("OVERLAPPING_WINDOWS_TREND_ONLY")

    n_valid = len(valid_vals)
    total_dur = float(sum(valid_durs))
    if n_valid == 0:
        return ConditionWindowSummary(
            n_valid=0,
            n_excluded=excluded,
            total_valid_duration_s=0.0,
            mean=None,
            median=None,
            sample_std=None,
            cv=None,
            cv_unavailable_reason="NO_VALID_WINDOWS",
            trend_only=overlapping,
            warnings=tuple(warnings),
        )

    arr = np.asarray(valid_vals, dtype=np.float64)
    mean_v = float(np.mean(arr))
    median_v = float(np.median(arr))
    sample_std_v = float(np.std(arr, ddof=1)) if n_valid >= 2 else None

    cv_v: float | None = None
    cv_reason: str | None = None
    if not ratio_scale:
        cv_reason = "NOT_RATIO_SCALE_METRIC"
    elif n_valid < 2 or sample_std_v is None:
        cv_reason = "INSUFFICIENT_WINDOWS_FOR_STD"
    elif min_positive_mean is None or min_positive_mean <= 0.0:
        cv_reason = "MIN_POSITIVE_MEAN_NOT_DEFINED"
    elif mean_v < float(min_positive_mean):
        cv_reason = "MEAN_NOT_AWAY_FROM_ZERO"
    else:
        cv_v = float(sample_std_v / mean_v)

    return ConditionWindowSummary(
        n_valid=n_valid,
        n_excluded=excluded,
        total_valid_duration_s=total_dur,
        mean=mean_v,
        median=median_v,
        sample_std=sample_std_v,
        cv=cv_v,
        cv_unavailable_reason=cv_reason,
        trend_only=overlapping,
        warnings=tuple(warnings),
    )


def compare_condition_summaries(
    summary_a: ConditionWindowSummary,
    summary_b: ConditionWindowSummary,
    *,
    metric_name: str,
    unit: str,
    mode: str = "condition_mean",
    paired_a: dict[str, float] | None = None,
    paired_b: dict[str, float] | None = None,
) -> ConditionComparisonDelta:
    """Compute B - A delta using condition means or explicitly keyed pairs (never list index)."""
    if metric_name.casefold() in {"state_index", "microstate_label", "hmm_state_id", "cluster_label", "cap_state_id"}:
        return ConditionComparisonDelta(
            mode=mode, status="blocked", delta_mean=None, delta_median=None, delta_sample_std=None,
            n_pairs=0, unit=unit, reasons=("STATE_LABEL_SUBTRACTION_FORBIDDEN",),
        )

    reasons: list[str] = []
    if summary_a.trend_only or summary_b.trend_only:
        return ConditionComparisonDelta(
            mode=mode, status="blocked", delta_mean=None, delta_median=None, delta_sample_std=None,
            n_pairs=0, unit=unit, reasons=("OVERLAPPING_WINDOWS_TREND_ONLY",),
        )
    if summary_a.n_valid == 0 or summary_b.n_valid == 0:
        return ConditionComparisonDelta(
            mode=mode, status="blocked", delta_mean=None, delta_median=None, delta_sample_std=None,
            n_pairs=0, unit=unit, reasons=("NO_VALID_WINDOWS",),
        )

    if mode == "paired_windows":
        if not paired_a or not paired_b:
            return ConditionComparisonDelta(
                mode=mode, status="blocked", delta_mean=None, delta_median=None, delta_sample_std=None,
                n_pairs=0, unit=unit, reasons=("EXPLICIT_PAIR_KEYS_REQUIRED",),
            )
        common_keys = sorted(set(paired_a.keys()) & set(paired_b.keys()))
        if not common_keys:
            return ConditionComparisonDelta(
                mode=mode, status="blocked", delta_mean=None, delta_median=None, delta_sample_std=None,
                n_pairs=0, unit=unit, reasons=("NO_MATCHING_PAIR_KEYS",),
            )
        unmatched = (set(paired_a.keys()) ^ set(paired_b.keys()))
        if unmatched:
            reasons.append(f"UNMATCHED_PAIR_KEYS:{len(unmatched)}")
        diffs = np.asarray([float(paired_b[k]) - float(paired_a[k]) for k in common_keys], dtype=np.float64)
        d_mean = float(np.mean(diffs))
        d_med = float(np.median(diffs))
        d_std = float(np.std(diffs, ddof=1)) if diffs.size >= 2 else None
        return ConditionComparisonDelta(
            mode=mode,
            status="warning" if reasons else "comparable",
            delta_mean=d_mean,
            delta_median=d_med,
            delta_sample_std=d_std,
            n_pairs=int(diffs.size),
            unit=unit,
            reasons=tuple(reasons),
        )

    if summary_a.mean is None or summary_b.mean is None:
        return ConditionComparisonDelta(
            mode=mode, status="blocked", delta_mean=None, delta_median=None, delta_sample_std=None,
            n_pairs=0, unit=unit, reasons=("NO_VALID_WINDOWS",),
        )
    return ConditionComparisonDelta(
        mode="condition_mean",
        status="comparable",
        delta_mean=float(summary_b.mean - summary_a.mean),
        delta_median=(float(summary_b.median - summary_a.median) if (summary_a.median is not None and summary_b.median is not None) else None),
        delta_sample_std=None,
        n_pairs=0,
        unit=unit,
        reasons=(),
    )
