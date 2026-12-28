"""Prepare formula-resolved role signals through the shared offline filter/cache."""

from collections.abc import Sequence
from typing import Any

import numpy as np

from app.core.recording_time import floor_sample
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.scientific.electrodes.signals import ElectrodeSignalWindow, pipeline_evidence


def load_electrode_signals(
    context: Any, *, roles: Sequence[str], start_s: float, window_s: float, notch_hz: float | None = 50.0,
    channels: Sequence[str] | None = None,
) -> ElectrodeSignalWindow:
    """Keep derived roles outside the reviewed ICA channel space."""
    context.validate_source_identity()
    if not np.isfinite(start_s) or not np.isfinite(window_s) or start_s < 0 or window_s <= 0:
        raise ValueError("ELECTRODE_SIGNAL_RANGE_INVALID: expected finite positive window")
    start = floor_sample(start_s, context.sfreq_hz)
    end = start + int(round(window_s * context.sfreq_hz))
    if end > int(round(context.duration_s * context.sfreq_hz)) or end <= start:
        raise ValueError("ELECTRODE_SIGNAL_RANGE_INVALID: requested window exceeds recording")
    provenance = context._recordings.analysis_signal_provenance(context._recording)
    available = {name.casefold(): name for name in context.channel_names}
    try:
        selected = [available[name.casefold()] for name in channels] if channels is not None else context.channel_names
    except KeyError as exc:
        raise ValueError("ELECTRODE_ROLES_UNAVAILABLE: requested source channel not found") from exc
    plan = resolve_electrode_roles(
        selected, roles, formulas=provenance.get("formulas"),
        hardware_reference=provenance.get("hardware_reference"),
    )
    names = tuple(dict.fromkeys((*plan.source_channels, *plan.channels)))
    # ICA decisions bind both the physical channel order and the joint validity
    # mask. Injecting a derived electrode changes both before model validation.
    removal = context._artifact_removal_spec
    derive_after_ica = plan.virtual_oz is not None and removal is not None and removal.method == "ica_infomax"
    source_names = plan.source_channels if derive_after_ica else names
    low, high = ANALYSIS_CONTRACT["bandpass_hz"]
    prepared = context._offline_preprocessing.prepare_continuous(
        context._recording, low_hz=low, high_hz=high, notch_hz=notch_hz,
        channels=list(source_names), requested_channels_only=True,
        virtual_oz=None if derive_after_ica else plan.virtual_oz,
        execution_context=context.execution_context, bad_channel_spec=context._bad_channel_spec,
        artifact_rejection_spec=context._artifact_rejection_spec,
        artifact_removal_spec=context._artifact_removal_spec,
    )
    if prepared.sfreq != context.sfreq_hz or end > len(prepared.data):
        raise ValueError("ELECTRODE_SIGNAL_SOURCE_CHANGED: prepared sampling rate or bounds differ")
    try:
        indexes = [prepared.channel_names.index(name) for name in source_names]
    except ValueError as exc:
        raise ValueError("ELECTRODE_ROLES_UNAVAILABLE: a required source was removed by preprocessing") from exc
    values = np.ascontiguousarray(prepared.data[start:end, indexes], dtype=np.float64)
    if derive_after_ica:
        oz = plan.virtual_oz.synthesize(values, source_names)
        values = np.column_stack((values, oz))
    values.flags.writeable = False
    context.validate_source_identity()
    evidence = pipeline_evidence(plan, names, notch_hz=notch_hz, scope="whole_recording_before_window_slice")
    if derive_after_ica:
        for section in (evidence, evidence["electrode_roles"]):
            section["virtual_oz"]["stage"] = "after_reviewed_ica"
    evidence["shared_preprocessing"].update({
        "prepared_source_identity": prepared.contract.identity,
        "artifact_removal": prepared.artifact_removal_evidence,
    })
    evidence["sample_range"] = {"start_sample": start, "end_sample": end, "sfreq_hz": prepared.sfreq}
    return ElectrodeSignalWindow(values, names, plan, prepared.sfreq, start, end, evidence)
