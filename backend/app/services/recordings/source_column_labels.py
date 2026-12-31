"""Resolve imported channel bindings before deriving montage outputs."""

import json


def snapshot_field(item: dict, name: str, default=None):
    return next((value for key, value in item.items() if key.casefold() == name.casefold()), default)


def imported_source_channel_labels(recording) -> tuple[str, ...]:
    """Resolve mapped input labels independently of a selected montage's output channels."""
    return mapped_source_labels(
        recording.raw_channel_labels, recording.channel_types,
        json.loads(recording.import_channel_configuration_snapshot_json),
        json.loads(recording.import_channel_column_mapping_json),
    )


def mapped_source_labels(raw_labels, channel_types, snapshot, bindings) -> tuple[str, ...]:
    """Keep source order and reserve mapped EEG labels before naming non-EEG columns."""
    mapping = {
        int(item["source_column"]): int(item["native_channel_index"])
        for item in bindings
    }
    configured = {
        int(snapshot_field(item, "NativeChannelIndex")): item
        for item in snapshot_field(snapshot, "Channels", [])
    }
    names = [
        str(snapshot_field(configured[native_index], "ElectrodeLabel", "")).strip() or raw_label
        if (native_index := mapping.get(index)) in configured and channel_type.casefold() == "eeg"
        else raw_label
        for index, (raw_label, channel_type) in enumerate(
            zip(raw_labels, channel_types, strict=True)
        )
    ]
    if "ImportReview" in snapshot:
        reserved = {names[i].casefold() for i in mapping}
        for i, name in enumerate(names):
            if i not in mapping and name.casefold() in reserved:
                names[i] = f"{name} [源列 {i + 1}]"
    return tuple(names)
