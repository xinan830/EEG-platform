"""Sample-addressed V/float64 readers; no whole-file production preload."""

from __future__ import annotations

from bisect import bisect_right
from collections import OrderedDict
from concurrent.futures import Future
from functools import lru_cache
import mmap
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Protocol

import numpy as np

from app.services.recordings.physiological_identity_sources import edf_import_channel_role
from app.services.recordings.edf_timeline import validate_record_timeline
from app.services.recordings.wpf_recording import (
    WpfRecordingError,
    WpfRecordingFacts,
    inspect_wpf_recording,
    wpf_source_signature,
)


class SampleReader(Protocol):
    def read(
        self,
        start: int,
        stop: int,
        channels: list[int] | None = None,
        check_cancelled: Callable[[], None] | None = None,
    ) -> np.ndarray: ...

    def source_gaps(self, start: int, stop: int) -> tuple[range, ...]: ...

    def close(self) -> None: ...


class WpfRecordingFactsCache:
    """Reuse validated immutable WPF metadata without sharing reader state."""

    def __init__(self, max_entries: int = 4):
        if max_entries < 1:
            raise ValueError("WPF 记录 facts 缓存容量必须大于零")
        self._max_entries = max_entries
        self._lock = RLock()
        self._entries: OrderedDict[tuple[str, str], WpfRecordingFacts] = OrderedDict()
        self._inflight: dict[tuple[str, str], Future[WpfRecordingFacts]] = {}

    def remember(self, facts: WpfRecordingFacts) -> None:
        key = (str(facts.root), facts.source_sha256)
        with self._lock:
            self._store(key, facts)

    def get(self, directory: str | Path, expected_sha256: str | None) -> WpfRecordingFacts:
        root = Path(directory).expanduser().resolve()
        if not expected_sha256:
            return inspect_wpf_recording(root)
        key = (str(root), expected_sha256)
        signature = wpf_source_signature(root)
        with self._lock:
            facts = self._entries.get(key)
            if facts is not None and facts.source_signature == signature:
                self._entries.move_to_end(key)
                return facts
            self._entries.pop(key, None)
            future = self._inflight.get(key)
            owner = future is None
            if owner:
                future = Future()
                self._inflight[key] = future
        if not owner:
            return future.result()
        try:
            facts = inspect_wpf_recording(root)
            if facts.source_sha256 != expected_sha256:
                raise WpfRecordingError(
                    "WPF_RECORDING_SOURCE_IDENTITY_MISMATCH",
                    "WPF 记录内容与已注册的源身份不一致。",
                )
            if facts.source_signature != wpf_source_signature(root):
                raise WpfRecordingError(
                    "WPF_RECORDING_SOURCE_CHANGED_DURING_READ",
                    "读取期间 WPF 记录源发生变化，请重新注册后再分析。",
                )
            with self._lock:
                self._store(key, facts)
            future.set_result(facts)
            return facts
        except BaseException as exc:
            future.set_exception(exc)
            future.exception()
            raise
        finally:
            with self._lock:
                self._inflight.pop(key, None)

    def _store(self, key: tuple[str, str], facts: WpfRecordingFacts) -> None:
        self._entries[key] = facts
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def stats(self) -> tuple[int, int]:
        with self._lock:
            count = len(self._entries)
            return (count, count * 4096)


class ArraySampleReader:
    """Adapter for in-memory sources and synthetic test providers."""
    def __init__(self, data: Any, sfreq: float, names: list[str]):
        self.data = np.asarray(data, dtype=float)
        self.sfreq = float(sfreq)
        self.names = tuple(names)
        self.sample_count = len(self.data)

    def read(self, start: int, stop: int, channels: list[int] | None = None,
             check_cancelled: Callable[[], None] | None = None) -> np.ndarray:
        if check_cancelled is not None:
            check_cancelled()
        return self.data[start:stop] if channels is None else self.data[start:stop, channels]

    def source_gaps(self, start: int, stop: int) -> tuple[range, ...]:
        return ()

    def close(self) -> None:
        pass


class WpfSampleReader:
    def __init__(self, source: str | Path | WpfRecordingFacts, *, voltage_channels: bool = False,
                 stream_indexes: tuple[int, ...] | None = None):
        self.facts = source if isinstance(source, WpfRecordingFacts) else inspect_wpf_recording(source)
        self.batches = self.facts.batches
        self.first_counter = self.batches[0][0]
        self.starts = [item[0] - self.first_counter for item in self.batches]
        self.sfreq = self.facts.sampling_rate_hz
        self.sample_count = self.facts.sample_count
        from app.services.recordings.physiological_channel_identity import is_known_non_physiological_kind
        self.stream_indexes = stream_indexes if stream_indexes is not None else (
            tuple(ch.stream_index for ch in self.facts.channels
                  if ch.unit == "V" and ch.label.strip() and not is_known_non_physiological_kind(ch.kind))
            if voltage_channels else self.facts.eeg_indexes)
        channels_by_stream = {ch.stream_index: ch for ch in self.facts.channels}
        self.names = tuple(channels_by_stream[i].label for i in self.stream_indexes)
        self._maps: dict[Path, mmap.mmap] = {}
        self._map_lock = RLock()

    def _mapped_file(self, path: Path) -> mmap.mmap:
        with self._map_lock:
            mapped = self._maps.get(path)
            if mapped is not None:
                return mapped
            try:
                with path.open("rb") as stream:
                    mapped = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ)
            except (OSError, ValueError) as exc:
                raise ValueError(f"WPF sample block is unreadable: {path.name}") from exc
            self._maps[path] = mapped
            return mapped

    def read(self, start: int, stop: int, channels: list[int] | None = None,
             check_cancelled: Callable[[], None] | None = None) -> np.ndarray:
        if not 0 <= start <= stop <= self.sample_count:
            raise ValueError("sample range is outside the recording")
        selected = list(range(len(self.names))) if channels is None else channels
        stream_indexes = [self.stream_indexes[i] for i in selected]
        values = np.full((stop - start, len(selected)), np.nan, dtype=float)
        first_batch = max(0, bisect_right(self.starts, start) - 1)
        group: list[tuple[int, int, int, int, int, Path]] = []
        group_path: Path | None = None

        def flush_group() -> None:
            if not group:
                return
            if check_cancelled is not None:
                check_cancelled()
            path = group[0][5]
            mapped = self._mapped_file(path)
            first_counter, _count, first_channels, _ticks, first_offset, _ = group[0]
            first_offset += max(0, start - (first_counter - self.first_counter)) * first_channels * 8
            last_counter, last_count, last_channels, _ticks, last_offset, _ = group[-1]
            end_offset = last_offset + min(last_count, stop - (last_counter - self.first_counter)) * last_channels * 8
            if end_offset > len(mapped):
                raise ValueError(f"WPF sample block is truncated: {path.name}")
            # WPF recordings contain tiny payloads; one contiguous copy avoids one I/O fault per batch.
            raw = mapped[first_offset:end_offset]
            for counter, count, channel_count, _ticks, offset, _ in group:
                if check_cancelled is not None:
                    check_cancelled()
                batch_start = counter - self.first_counter
                left, right = max(start, batch_start), min(stop, batch_start + count)
                if right <= left:
                    continue
                relative_offset = offset + (left - batch_start) * channel_count * 8 - first_offset
                data = np.frombuffer(
                    raw, dtype="<f8", count=(right - left) * channel_count,
                    offset=relative_offset,
                ).reshape(right - left, channel_count)
                values[left - start:right - start] = data[:, stream_indexes]

        for batch in self.batches[first_batch:]:
            counter, count, channel_count, _ticks, _offset, path = batch
            if check_cancelled is not None:
                check_cancelled()
            batch_start = counter - self.first_counter
            if batch_start >= stop:
                break
            if group_path is not None and path != group_path:
                flush_group()
                group.clear()
            group_path = path
            group.append(batch)
        flush_group()
        return values

    def source_gaps(self, start: int, stop: int) -> tuple[range, ...]:
        """Return missing source intervals in recording-relative sample coordinates."""
        gaps: list[range] = []
        cursor = start
        first_batch = max(0, bisect_right(self.starts, start) - 1)
        for counter, count, _channels, _ticks, _offset, _path in self.batches[first_batch:]:
            batch_start = counter - self.first_counter
            if batch_start >= stop:
                break
            batch_end = batch_start + count
            if batch_start > cursor:
                gaps.append(range(cursor, min(batch_start, stop)))
            cursor = max(cursor, batch_end)
            if cursor >= stop:
                break
        if cursor < stop:
            gaps.append(range(cursor, stop))
        return tuple(gaps)

    def close(self) -> None:
        with self._map_lock:
            maps = tuple(self._maps.values())
            self._maps.clear()
            for mapped in maps:
                mapped.close()


class EdfHeaderCache:
    """Per access service, cache only lazy header templates for verified display reads."""

    def __init__(self, validate: Callable[[Path, tuple[int, ...]], None]):
        @lru_cache(maxsize=2)
        def header(factory, path, signature, source_sha256):
            # The digest and signature partition entries even when a path is reused.
            raw = factory(path, preload=False, verbose=False)
            try:
                validate(path, signature)
                return raw
            finally:
                # Lazy EDF/BDF reads reopen the file for each slice.
                raw.close()
        self._header = header

    def open(self, path: Path, extension: str, signature: tuple[int, ...], source_sha256: str, reuse: bool):
        import mne

        factory = mne.io.read_raw_bdf if extension == ".bdf" else mne.io.read_raw_edf
        if not reuse:
            return factory(path, preload=False, verbose=False)
        return self._header(factory, path, signature, source_sha256).copy()


class EdfSampleReader:
    @staticmethod
    def annotations(raw: Any):
        events, rejected = [], []
        durations = getattr(raw.annotations, "duration", ())
        for i, (onset, label) in enumerate(zip(raw.annotations.onset, raw.annotations.description)):
            duration = float(durations[i]) if i < len(durations) else 0
            events.append({"elapsed_s": float(onset), "label": str(label), "duration_s": duration})
            if duration > 0 and str(label).strip().casefold().startswith(("bad", "坏段")):
                start = float(onset - getattr(raw, "first_time", 0))
                rejected.append((start, start + duration))
        return tuple(events), tuple(rejected)

    def __init__(self, raw: Any, physical_range_overrides_json: str | None = None):
        self.raw = raw
        self.sfreq = float(raw.info["sfreq"])
        self.names = tuple(raw.ch_names)
        self.sample_count = int(raw.n_times)
        from app.services.recordings.recording_calibration import calibration_coefficients
        self._calibration_scale, self._calibration_offset = calibration_coefficients(raw, physical_range_overrides_json)

    def read(self, start: int, stop: int, channels: list[int] | None = None,
             check_cancelled: Callable[[], None] | None = None) -> np.ndarray:
        if check_cancelled is not None:
            check_cancelled()
        values = self.raw.get_data(picks=channels, start=start, stop=stop).T
        if self._calibration_scale:
            for column, source_index in enumerate(channels or range(len(self.names))):
                if source_index in self._calibration_scale:
                    values[:, column] = (values[:, column] * self._calibration_scale[source_index]
                                         + self._calibration_offset[source_index])
        if check_cancelled is not None:
            check_cancelled()
        return values

    def source_gaps(self, start: int, stop: int) -> tuple[range, ...]:
        return ()

    def close(self) -> None:
        self.raw.close()


def finite_values_or_none(values: Any) -> list[list[float | None]]:
    """Convert a 2D numeric array to JSON-safe rows, mapping non-finite cells to None."""
    arr = np.asarray(values)
    return np.where(np.isfinite(arr), arr, None).astype(object).tolist()


def open_edf_bdf_header(path: Path):
    """Open a lazy reader; the caller owns its context."""
    import mne

    validate_record_timeline(path)

    reader = mne.io.read_raw_bdf if path.suffix.lower() == ".bdf" else mne.io.read_raw_edf
    return reader(path, preload=False, verbose=False)


def read_edf_bdf_metadata(path: Path, *, resolve_type_prefixes: bool = True) -> tuple[float, float, list[str], list[str], list[str]]:
    with open_edf_bdf_header(path) as raw:
        return edf_bdf_metadata(raw, resolve_type_prefixes=resolve_type_prefixes)


def edf_bdf_metadata(raw: Any, *, resolve_type_prefixes: bool) -> tuple[float, float, list[str], list[str], list[str]]:
    names = list(raw.ch_names)
    original_units = getattr(raw, "_orig_units", {}) or {}
    units = [str(original_units.get(name, "unknown")) for name in names]
    types = list(raw.get_channel_types())
    # MNE's infer_types would also strip prefixes, changing stored source labels.
    if resolve_type_prefixes:
        types = [
            inferred if (inferred := edf_import_channel_role(label, kind, unit)) not in {"auxiliary", "unconfirmed"} else "misc"
            for label, kind, unit in zip(names, types, units, strict=True)
        ]
    return (
        float(raw.info["sfreq"]),
        float(raw.n_times / raw.info["sfreq"]),
        names,
        types,
        units,
    )
