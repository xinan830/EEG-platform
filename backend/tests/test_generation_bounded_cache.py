from dataclasses import dataclass

import pytest

from app.scientific.contracts.analysis_execution import (
    ResearchAnalysisCancelled,
    ResearchAnalysisExecutionControl,
)
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache


@dataclass
class Result:
    values: list[int]


def test_cache_returns_defensive_copies_and_keeps_lru_bound():
    cache = GenerationBoundedResponseCache[Result](4)
    generation = cache.snapshot_generation()
    source = Result([1])

    assert cache.put_if_current("a", "recording-a", generation, source)
    source.values.append(2)
    returned = cache.get("a", generation)
    assert returned == Result([1])
    returned.values.append(3)
    assert cache.get("a", generation) == Result([1])

    for key in ("b", "c", "d"):
        assert cache.put_if_current(key, "recording-b", generation, Result([]))
    assert cache.get("a", generation) == Result([1])
    assert cache.put_if_current("e", "recording-b", generation, Result([]))
    assert len(cache) == 4
    assert cache.get("b", generation) is None


def test_recording_invalidation_blocks_stale_reads_and_writes():
    cache = GenerationBoundedResponseCache[Result](4)
    generation = cache.snapshot_generation()
    assert cache.put_if_current("a", "recording-a", generation, Result([1]))

    assert cache.invalidate_recording("recording-a") == 1
    current_generation = cache.snapshot_generation()
    assert current_generation == generation + 1
    assert cache.get("a", generation) is None
    assert not cache.put_if_current("late", "recording-a", generation, Result([2]))
    assert cache.get("late", current_generation) is None


def test_clear_invalidates_inflight_generation():
    cache = GenerationBoundedResponseCache[Result](4)
    generation = cache.snapshot_generation()
    cache.clear()

    assert cache.get("missing", generation) is None
    assert not cache.put_if_current("late", "recording", generation, Result([]))
    assert len(cache) == 0


def test_cancelled_execution_cannot_publish_cache_entry():
    cache = GenerationBoundedResponseCache[Result](4)
    generation = cache.snapshot_generation()
    control = ResearchAnalysisExecutionControl()
    control.cancel()

    with pytest.raises(ResearchAnalysisCancelled):
        control.publish_if_active(
            lambda: cache.put_if_current("cancelled", "recording", generation, Result([1]))
        )

    assert cache.get("cancelled", generation) is None


def test_byte_budget_lru_replacement_and_oversize_are_independent_of_entry_limit():
    cache = GenerationBoundedResponseCache[bytes](10, max_bytes=4096)
    gen = cache.snapshot_generation()
    for key in "ab":
        assert cache.put_if_current(key, key, gen, bytes(1500))
    assert cache.get("a", gen) is not None
    assert cache.put_if_current("c", "c", gen, bytes(1500))
    assert cache.get("b", gen) is None
    assert 3000 <= cache.estimated_bytes <= 4096
    assert not cache.put_if_current("a", "a", gen, bytes(5000))
    assert cache.get("a", gen) is None and cache.get("c", gen) is not None
    assert cache.invalidate_recording("c") == 1
    assert cache.estimated_bytes == 0


def test_nested_result_budget_counts_reused_payload_once_and_clear_releases_it():
    from pydantic import BaseModel

    class Payload(BaseModel):
        frames: list[str]

    cache = GenerationBoundedResponseCache[Payload](4, max_bytes=8192)
    gen = cache.snapshot_generation()
    data = "a" * 5000
    assert cache.put_if_current("a", "r", gen, Payload(frames=[data, data]))
    assert not cache.put_if_current("b", "r", gen, Payload(frames=[data, "b" * 5000]))
    assert cache.get("a", gen).frames == [data, data]
    cache.clear()
    assert cache.estimated_bytes == 0
