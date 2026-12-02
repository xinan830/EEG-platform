"""Formula-verified live roles feeding the existing shared scientific window cache."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import numpy as np

from app.scientific.contracts.preprocessing import live_spectral_filter_spec
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.scientific.electrodes.roles import slice_block_channels
from app.scientific.electrodes.signals import ElectrodeSignalWindow, pipeline_evidence
from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
from app.services.recordings.sample_access_contract import SampleBlock


def prepare_live_electrode_signals(
    service: LiveScientificPreprocessingService, session_id: str, block: SampleBlock, *,
    roles: Sequence[str], formulas: Sequence[dict[str, Any]] | None = None,
    hardware_reference: Any = None, notch_hz: float | None = 50.0,
) -> ElectrodeSignalWindow:
    plan = resolve_electrode_roles(block.channel_names, roles, formulas=formulas, hardware_reference=hardware_reference)
    values, names = slice_block_channels(block.values_v, block.channel_names, plan.source_channels)
    # Missing intervals may contain finite transport placeholders; never analyze them.
    if block.unavailable_intervals:
        values = values.copy()
        for interval in block.unavailable_intervals:
            start = max(block.start_sample, interval.start_sample) - block.start_sample
            end = min(block.end_sample, interval.end_sample) - block.start_sample
            affected = {name.casefold() for name in interval.channels}
            for index, name in enumerate(names):
                if end > start and (not affected or name.casefold() in affected):
                    values[start:end, index] = np.nan
    if plan.virtual_oz:
        values = np.column_stack((values, plan.virtual_oz.synthesize(values, names)))
        names = (*names, plan.virtual_oz.name)
    needed = {name.casefold() for name in names}
    intervals = tuple(item for item in block.unavailable_intervals
                      if not item.channels or needed.intersection(name.casefold() for name in item.channels))
    projected = replace(block, values_v=values, channel_names=names, channel_units=("V",) * len(names),
                        unavailable_intervals=intervals)
    spec = live_spectral_filter_spec(notch_hz=notch_hz)
    prepared = service.prepare_window(session_id, projected, spec, channel_isolation=True)
    evidence = pipeline_evidence(plan, names, notch_hz=notch_hz, scope=spec.scope)
    evidence["shared_preprocessing"]["offline_equivalent"] = False
    evidence["sample_range"] = {"start_sample": block.start_sample, "end_sample": block.end_sample,
                                "sfreq_hz": block.sampling_rate_hz}
    evidence["montage_revision"] = getattr(block.source_identity, "montage_revision", None)
    return ElectrodeSignalWindow(prepared.values_v, names, plan, prepared.sampling_rate_hz,
                                 prepared.start_sample, prepared.end_sample, evidence)
