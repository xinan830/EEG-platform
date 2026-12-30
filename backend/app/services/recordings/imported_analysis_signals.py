"""Imported EDF/BDF sidecar channel and montage resolution for offline analysis."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace

from app.models.recording import RecordingSummary
from app.services.recordings.acquisition_analysis_signals import (
    AcquisitionSignal,
    AcquisitionSignalView,
    _materialize_template_positions,
    _catalogue_entry,
    _catalogue_projection_key,
    _channel_kind,
    _field,
    _read_acquisition_signal_view,
)
from app.services.recordings.wpf_recording import WpfRecordingError


def imported_source_channel_labels(recording) -> tuple[str, ...]:
    """Resolve mapped input labels independently of a selected montage's output channels."""
    snapshot = json.loads(recording.import_channel_configuration_snapshot_json)
    mapping = {
        int(item["source_column"]): int(item["native_channel_index"])
        for item in json.loads(recording.import_channel_column_mapping_json)
    }
    configured = {
        int(_field(item, "NativeChannelIndex")): item
        for item in _field(snapshot, "Channels", [])
    }
    return tuple(
        str(_field(configured[native_index], "ElectrodeLabel", "")).strip() or raw_label
        if (native_index := mapping.get(index)) in configured and channel_type.casefold() == "eeg"
        else raw_label
        for index, (raw_label, channel_type) in enumerate(
            zip(recording.raw_channel_labels, recording.channel_types, strict=True)
        )
    )


def resolve_imported_analysis_channels(summary: RecordingSummary) -> tuple[str, ...]:
    """Resolve enabled raw EEG analysis channels in source order (excluding disabled/non-EEG)."""
    channel_metadata_aligned = len(summary.channels) == len(summary.channel_types)
    if summary.import_channel_configuration_snapshot_json:
        if not channel_metadata_aligned:
            raise ValueError("RECORDING_CHANNEL_METADATA_MISMATCH: 导入通道类型与文件通道数量不匹配")
        snapshot = json.loads(summary.import_channel_configuration_snapshot_json)
        configured_channels = _field(snapshot, "Channels", []) or []
        from app.services.recordings.physiological_channel_identity import parse_physiological_identity
        from app.services.recordings.physiological_identity_sources import validated_import_identities_v2
        raw_labels = tuple(summary.raw_channel_labels or summary.channels)
        units = tuple(getattr(summary, "channel_units", ()))
        raw_units = units if len(units) == len(raw_labels) else ("uV",) * len(raw_labels)
        explicit_by_col = {
            item["SourceColumn"]: item["identity"]
            for item in validated_import_identities_v2(snapshot, raw_labels, raw_units)
        }
        if summary.import_channel_column_mapping_json:
            mapping = {
                int(item["source_column"]): int(item["native_channel_index"])
                for item in json.loads(summary.import_channel_column_mapping_json)
            }
            configured_by_index = {
                int(_field(channel, "NativeChannelIndex")): channel
                for channel in configured_channels
            }
            return tuple(
                label
                for index, (label, kind) in enumerate(zip(summary.channels, summary.channel_types))
                if kind.casefold() == "eeg"
                and (entry := configured_by_index.get(mapping.get(index))) is not None
                and _field(entry, "IsSelectedForDisplay") is True
                and bool(str(_field(entry, "ElectrodeLabel", "")).strip())
                and parse_physiological_identity(_field(entry, "PhysiologicalIdentity"), channel_name=label).is_eeg_primary
                and (index not in explicit_by_col or explicit_by_col[index].is_eeg_primary)
            )
        enabled = {
            str(_field(channel, "ElectrodeLabel", "")).strip().casefold()
            for channel in configured_channels
            if _field(channel, "IsSelectedForDisplay") is True
            and str(_field(channel, "ElectrodeLabel", "")).strip()
        }
        return tuple(
            label
            for label, kind in zip(summary.channels, summary.channel_types)
            if kind.casefold() == "eeg" and label.strip().casefold() in enabled
        )
    if channel_metadata_aligned:
        return tuple(
            label for label, kind in zip(summary.channels, summary.channel_types)
            if kind.casefold() == "eeg"
        ) or summary.channels
    return summary.channels


def _common_input_option(recording):
    """Offer a session-only assertion, never infer a reference from electrode names."""
    from app.services.recordings.recording_channel_roles import resolve_recording_roles
    from app.services.recordings.physiological_identity_sources import _standard_eeg_sites, imported_eeg_kind

    if (recording.extension not in {".edf", ".bdf"} or not recording.source_sha256
            or recording.import_acquisition_montage_snapshot_json or recording.import_montage_catalogue_snapshot_json
            or not recording.import_channel_configuration_snapshot_json or not recording.import_channel_column_mapping_json):
        return None
    snapshot = json.loads(recording.import_channel_configuration_snapshot_json)
    if "ImportReview" not in snapshot:
        return None
    labels = imported_source_channel_labels(recording)
    columns = [i for i, kind in enumerate(recording.channel_types) if kind.casefold() == "eeg"]
    if (len(columns) < 2 or len(recording.channel_units) != len(labels)
            or len(set(s.casefold() for s in labels)) != len(labels)
            or json.loads(recording.import_channel_column_mapping_json) != [
                {"source_column": i, "native_channel_index": i} for i in columns]
            or [ch["NativeChannelIndex"] for ch in snapshot["Channels"] if ch["IsSelectedForDisplay"]] != columns):
        return None
    roles = resolve_recording_roles(None, recording)
    if [i for i, role in enumerate(roles) if role.identity.is_eeg_primary] != columns:
        return None
    sources, signals, references = {}, [], set()
    for i in columns:
        name = labels[i]
        raw = recording.raw_channel_labels[i]
        suffix = raw.partition("-")[2].strip().upper()
        references.add(suffix)
        if (name.upper() not in _standard_eeg_sites() or imported_eeg_kind(raw, name) != 1
                or suffix not in {"", "REF", "A1", "A2", "M1", "M2"} or len(references) > 1):
            return None
        sources[name] = {"native_channel_index": i, "stream_index": i, "unit": "V", "kind": "reference"}
        signals.append(AcquisitionSignal(name, name, (), "originalhardwarereference"))
    digest = hashlib.sha256(json.dumps(
        ["import-common-v1", recording.id, recording.source_sha256, recording.raw_channel_labels,
         recording.channel_units, recording.channel_identities, recording.import_physical_range_overrides_json,
         sources, snapshot],
        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    positions = {name: {"enabled": True} for name in sources}
    _materialize_template_positions(positions)
    return AcquisitionSignalView(tuple(signals), {
        "signal_mode": "acquisition_montage", "projection_version": "import-common-v1",
        "analysis_reference": "user_confirmed_common_reference", "snapshot_source": "import_user_confirmation",
        "snapshot_sha256": digest, "montage_id": "confirm-common-" + digest,
        "montage_label": "原始导联（用户确认共同参考）", "source_mapping": sources,
        "hardware_reference": None, "hardware_ground": None, "map_positions": positions,
        "formulas": [{"name": s.name, "positive": s.positive, "negative_kind": s.kind,
                      "negative_labels": []} for s in signals],
    })


def read_imported_acquisition_signal_view(
    recording, montage_id: str | None = None,
) -> AcquisitionSignalView:
    """Resolve an imported EDF/BDF montage from its hash-bound sidecar snapshots."""
    try:
        if not recording.import_channel_configuration_snapshot_json or not recording.import_channel_column_mapping_json:
            raise ValueError("recording has no verified channel binding")
        if not recording.import_montage_configuration_snapshot_json:
            option = _common_input_option(recording)
            if option is None or montage_id != option.provenance["montage_id"]:
                raise ValueError("未明确确认当前录音的共同参考，或通道映射已改变")
            return option
        snapshot = json.loads(recording.import_channel_configuration_snapshot_json)
        mapping = {
            int(item["source_column"]): int(item["native_channel_index"])
            for item in json.loads(recording.import_channel_column_mapping_json)
        }
        configured = {
            int(_field(item, "NativeChannelIndex")): item
            for item in _field(snapshot, "Channels", [])
        }
        source_channels = []
        source_labels = imported_source_channel_labels(recording)
        for index, (_label, channel_type) in enumerate(
            zip(recording.raw_channel_labels, recording.channel_types, strict=True)
        ):
            entry = configured.get(mapping.get(index)) if channel_type.casefold() == "eeg" else None
            source_channels.append({
                "Label": source_labels[index],
                "StreamIndex": index,
                "NativeChannelIndex": mapping.get(index, index),
                "Kind": _channel_kind(_field(entry, "ExpectedKind")) if entry else channel_type,
                "Unit": "V",
            })
        hardware = {
            "channel_configuration_snapshot_json": recording.import_channel_configuration_snapshot_json,
            "acquisition_montage_snapshot_json": recording.import_acquisition_montage_snapshot_json,
            "montage_configuration_snapshot_json": recording.import_montage_configuration_snapshot_json,
            "montage_catalogue_snapshot_json": recording.import_montage_catalogue_snapshot_json,
        }
        manifest = {"HardwareConfiguration": hardware, "Channels": source_channels}
        return _read_acquisition_signal_view(manifest, montage_id)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise WpfRecordingError("ACQUISITION_MONTAGE_UNVERIFIABLE", f"导入记录的导联快照无法验证，不能用于分析：{exc}") from exc


def imported_montage_catalogue(recording) -> tuple[dict[str, object], ...]:
    """Describe only montage projections that were validated at import time."""
    if not recording.import_montage_configuration_snapshot_json:
        option = _common_input_option(recording)
        return (_catalogue_entry(option),) if option else ()
    profiles = json.loads(recording.import_montage_catalogue_snapshot_json or "[]")
    profile_ids = {str(_field(profile, "Id", "")) for profile in profiles}
    base = json.loads(recording.import_montage_configuration_snapshot_json)
    enabled_labels = {label.strip().casefold() for label in resolve_imported_analysis_channels(recording)}
    default_id = _field(json.loads(recording.import_acquisition_montage_snapshot_json or "{}"), "Id")
    default_id = default_id or _field(base, "Id")
    if str(_field(base, "Id", "")) not in profile_ids:
        profiles = [base, *profiles]
    entries = []
    seen = set()
    for profile in profiles:
        view = read_imported_acquisition_signal_view(recording, str(_field(profile, "Id", "")))
        entry = _catalogue_entry(view)
        for output in entry["outputs"]:
            dependencies = [output["formula"]["positive"], *output["formula"]["negative_labels"]]
            if any(label.casefold() not in enabled_labels for label in dependencies):
                output.update(available=False, unavailable_reason="required_input_channel_disabled")
        if entry["outputs"] and not any(output.get("available") is True for output in entry["outputs"]):
            first_reason = next(
                (output.get("unavailable_reason") for output in entry["outputs"] if output.get("unavailable_reason")),
                "required_input_channel_disabled",
            )
            entry.update(available=False, unavailable_reason=first_reason)
        entry["is_acquisition_default"] = entry["id"] == default_id
        key = _catalogue_projection_key(entry)
        if key not in seen:
            seen.add(key)
            entries.append(entry)
    return tuple(entries)


def enrich_imported_recording_summary(summary: RecordingSummary) -> RecordingSummary:
    """Attach enabled raw EEG analysis_channels and validated imported montage_catalogue."""
    if summary.import_channel_configuration_snapshot_json and not summary.import_montage_configuration_snapshot_json:
        snapshot = json.loads(summary.import_channel_configuration_snapshot_json)
        if "ImportReview" in snapshot and summary.import_channel_column_mapping_json:
            from app.services.recordings.physiological_identity_sources import imported_eeg_kind
            # Early preview imports used Bipolar for every EEG column. Keep the stored evidence intact.
            for ch in snapshot["Channels"]:
                col = ch["NativeChannelIndex"]
                if type(col) is not int or not 0 <= col < len(summary.raw_channel_labels):
                    raise ValueError("IMPORT_CHANNEL_BINDING_INVALID: 原始 EEG 通道列越界")
                ch["ExpectedKind"] = imported_eeg_kind(summary.raw_channel_labels[col], ch["ElectrodeLabel"])
            summary = replace(summary, import_channel_configuration_snapshot_json=json.dumps(snapshot))
    enriched = replace(summary, analysis_channels=resolve_imported_analysis_channels(summary))
    return replace(enriched, montage_catalogue=imported_montage_catalogue(enriched))
