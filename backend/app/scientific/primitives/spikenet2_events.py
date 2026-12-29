"""Pure candidate merging and coverage-union primitives for SpikeNet2 window scores."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class SpikeNet2ScoredWindow:
    """One globally indexed 128 Hz window score and validity record."""

    window_index: int
    start_s: float
    end_s: float
    raw_start_sample: int
    raw_end_sample: int
    score: float | None
    is_valid: bool
    invalid_reason: str | None = None
    suppressed_channel_count: int = 0
    suppressed_low_mask: int = 0
    suppressed_high_mask: int = 0


@dataclass(frozen=True)
class SpikeNet2MergedCandidate:
    """Merged candidate event spanning one or more valid qualifying windows."""

    span_start_s: float
    span_end_s: float
    representative_time_s: float
    representative_window_index: int
    peak_score: float
    window_count: int


def compute_valid_coverage_seconds(intervals: Sequence[tuple[float, float]]) -> float:
    """Return total duration of the union of half-open ``[start_s, end_s)`` intervals."""
    valid = [(float(s), float(e)) for s, e in intervals if e > s]
    if not valid:
        return 0.0
    valid.sort(key=lambda pair: (pair[0], pair[1]))
    total = 0.0
    cur_start, cur_end = valid[0]
    for start, end in valid[1:]:
        if start <= cur_end + 1e-12:
            if end > cur_end:
                cur_end = end
        else:
            total += cur_end - cur_start
            cur_start, cur_end = start, end
    total += cur_end - cur_start
    return total


def _is_window_usable(win: SpikeNet2ScoredWindow, max_suppressed_channels: int) -> bool:
    return bool(
        win.is_valid
        and win.score is not None
        and win.suppressed_channel_count <= max_suppressed_channels
    )


def _finalize_group(group: list[SpikeNet2ScoredWindow]) -> SpikeNet2MergedCandidate:
    # Representative moment is the center of the highest-scoring window; ties break to earliest.
    rep = max(group, key=lambda item: (float(item.score or 0.0), -item.window_index))
    return SpikeNet2MergedCandidate(
        span_start_s=group[0].start_s,
        span_end_s=group[-1].end_s,
        representative_time_s=0.5 * (rep.start_s + rep.end_s),
        representative_window_index=rep.window_index,
        peak_score=float(rep.score or 0.0),
        window_count=len(group),
    )


def _split_peak_group(group: list[SpikeNet2ScoredWindow], gap_s: float) -> list[SpikeNet2MergedCandidate]:
    """Separate local maxima by absolute time. Missing qualifying samples form valleys."""
    if len(group) == 1:
        return [_finalize_group(group)]
    peaks: list[int] = []
    scores = [float(w.score) for w in group]
    i = 0
    while i < len(group):
        j = i
        while (j + 1 < len(group) and group[j + 1].window_index == group[j].window_index + 1
               and scores[j + 1] == scores[i]):
            j += 1
        left = i == 0 or group[i].window_index > group[i - 1].window_index + 1 or scores[i] > scores[i - 1]
        right = j + 1 == len(group) or group[j + 1].window_index > group[j].window_index + 1 or scores[j] > scores[j + 1]
        if left and right:
            peaks.append(i)
        i = j + 1

    # Split at valleys first. A midpoint cut can assign a stronger shoulder to a weaker peak.
    regions = [(0, peaks[0])]
    for prev, peak in zip(peaks, peaks[1:]):
        cut = min(range(prev + 1, peak + 1), key=lambda k: (
            -1.0 if group[k].window_index > group[k - 1].window_index + 1 else scores[k]))
        start, last = regions[-1]
        if group[peak].start_s - group[last].start_s <= gap_s + 1e-9:
            if scores[peak] > scores[last]:
                regions[-1] = (start, peak)
        else:
            regions.append((cut, peak))
    starts = [start for start, _ in regions]
    return [_finalize_group(group[i:j]) for i, j in zip(starts, starts[1:] + [len(group)])]


def generate_spikenet2_candidates(
    windows: Sequence[SpikeNet2ScoredWindow],
    *,
    generation_threshold: float,
    merge_gap_s: float,
    max_suppressed_channels: int = 36,
    split_peaks: bool = False,
) -> tuple[tuple[SpikeNet2MergedCandidate, ...], float, float | None, float | None]:
    """Generate merged candidate events and union-coverage density from raw window scores.

    Never merges across any invalid/excluded window. When valid coverage is zero,
    returns ``((), 0.0, None, None)`` rather than fabricating a zero event rate.
    """
    if not (0.0 <= generation_threshold <= 1.0):
        raise ValueError(f"generation_threshold must be in [0, 1], got {generation_threshold}.")
    if merge_gap_s < 0.0:
        raise ValueError(f"merge_gap_s must be non-negative, got {merge_gap_s}.")
    if not windows:
        return ((), 0.0, None, None)

    ordered = sorted(windows, key=lambda item: item.window_index)
    by_index: dict[int, SpikeNet2ScoredWindow] = {w.window_index: w for w in ordered}
    usable = [w for w in ordered if _is_window_usable(w, max_suppressed_channels)]
    valid_coverage_s = compute_valid_coverage_seconds([(w.start_s, w.end_s) for w in usable])
    if valid_coverage_s <= 0.0:
        return ((), 0.0, None, None)

    qualifying = [w for w in usable if float(w.score or 0.0) >= generation_threshold]
    candidates: list[SpikeNet2MergedCandidate] = []
    def emit(items: list[SpikeNet2ScoredWindow]) -> None:
        if split_peaks:
            candidates.extend(_split_peak_group(items, merge_gap_s))
        else:
            candidates.append(_finalize_group(items))

    if qualifying:
        group = [qualifying[0]]
        for nxt in qualifying[1:]:
            prev = group[-1]
            gap_ok = (nxt.start_s - prev.end_s) <= merge_gap_s + 1e-9
            no_invalid_between = all(
                (mid in by_index) and _is_window_usable(by_index[mid], max_suppressed_channels)
                for mid in range(prev.window_index + 1, nxt.window_index)
            )
            if gap_ok and no_invalid_between:
                group.append(nxt)
            else:
                emit(group)
                group = [nxt]
        emit(group)

    valid_coverage_min = valid_coverage_s / 60.0
    density = len(candidates) / valid_coverage_min
    return (tuple(candidates), valid_coverage_s, valid_coverage_min, density)


def sleep_distribution(windows, max_suppressed, events, epochs):
    """Intersect the union of usable windows with disjoint half-open stage intervals."""
    from bisect import bisect_right

    starts = [ep.start_s for ep in epochs]
    def stage(t):
        index = bisect_right(starts, t) - 1
        return epochs[index].stage if index >= 0 and t < epochs[index].end_s else "unknown"

    coverage = dict.fromkeys(("W", "N1", "N2", "N3", "R", "unknown"), 0.0)
    counts = dict.fromkeys(coverage, 0)
    confirmed = counts.copy()
    last = 0.0
    for win in windows:
        if not _is_window_usable(win, max_suppressed):
            continue
        t = max(last, win.start_s)
        while t < win.end_s:
            i = bisect_right(starts, t)
            end = min(win.end_s, starts[i] if i < len(starts) else win.end_s)
            if i and t < epochs[i-1].end_s:
                end = min(end, epochs[i-1].end_s)
            coverage[stage(t)] += end - t
            t = end
        last = max(last, win.end_s)
    for event in events:
        key = stage(event["representative_time_s"])
        counts[key] += 1
        confirmed[key] += int(event["review_status"] == "confirmed")
    return [dict(stage=k, coverage_s=s, candidates=counts[k], confirmed=confirmed[k],
                 candidates_per_min=60 * counts[k] / s if s else None,
                 confirmed_per_min=60 * confirmed[k] / s if s else None)
            for k, s in coverage.items()]
