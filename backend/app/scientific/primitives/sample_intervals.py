"""Half-open sample intervals shared by offline analyses."""


def merge_bad_intervals(intervals: list[tuple[int, int]], total_samples: int) -> list[tuple[int, int]]:
    clamped = [
        (max(0, int(s)), min(total_samples, int(e)))
        for s, e in intervals
        if int(e) > int(s) and int(s) < total_samples and int(e) > 0
    ]
    if not clamped:
        return []
    clamped.sort()
    merged = [clamped[0]]
    for start, end in clamped[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged
