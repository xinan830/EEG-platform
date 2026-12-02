"""Add a derived time-domain Oz to the analysis view without modifying recordings."""

from dataclasses import replace

import numpy as np

from app.core.provenance import sha256_json
from app.scientific.electrodes.analysis_roles import VirtualOz
from app.services.recordings.recording_access import RecordingAccessSession


class VirtualOzSampleReader:
    def __init__(self, source: RecordingAccessSession, derivation: VirtualOz) -> None:
        self.source = source
        self.derivation = derivation
        self.names = (*source.channel_names, derivation.name)
        self._source_gaps: tuple[range, ...] = ()

    def read(self, start: int, stop: int, channels: list[int] | None = None, check_cancelled=None) -> np.ndarray:
        selected = self.names if channels is None else tuple(self.names[index] for index in channels)
        needs_virtual = self.derivation.name in selected
        needed = tuple(dict.fromkeys(
            [name for name in selected if name != self.derivation.name]
            + ([self.derivation.o1, self.derivation.o2] if needs_virtual else [])
        ))
        block = self.source.read_samples(start, stop, needed, check_cancelled=check_cancelled)
        self._source_gaps = tuple(range(item.start_sample, item.end_sample)
                                  for item in block.unavailable_intervals if item.reason == "source_gap")
        lookup = {name.casefold(): index for index, name in enumerate(block.channel_names)}
        virtual = self.derivation.synthesize(block.values_v, block.channel_names) if needs_virtual else None
        return np.column_stack([
            virtual if name == self.derivation.name else block.values_v[:, lookup[name.casefold()]]
            for name in selected
        ])

    def source_gaps(self, start: int, stop: int) -> tuple[range, ...]:
        return self._source_gaps

    def close(self) -> None:
        self.source.close()


def with_virtual_oz(source: RecordingAccessSession, derivation: VirtualOz) -> RecordingAccessSession:
    available = {name.casefold() for name in source.channel_names}
    if derivation.name.casefold() in available or not {derivation.o1.casefold(), derivation.o2.casefold()} <= available:
        raise ValueError("VIRTUAL_OZ_SOURCE_MISSING: virtual Oz conflicts with the available source channels")
    reader = VirtualOzSampleReader(source, derivation)
    identity = replace(source.identity, signal_view_sha256=sha256_json({
        "source_view": source.identity.signal_view_sha256, "virtual_oz": derivation.evidence(),
    }))
    return RecordingAccessSession(
        identity, reader, source.sampling_rate_hz, source.sample_count, reader.names, source.events,
        source._validate_source, serialize_reads=True, applied_bad_channel_spec=source.applied_bad_channel_spec,
    )
