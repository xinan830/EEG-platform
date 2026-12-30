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
        int(_field(item, "NativeChannelIndex")): item
        for item in _field(snapshot, "Channels", [])
    }
    names = [
        str(_field(configured[native_index], "ElectrodeLabel", "")).strip() or raw_label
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
        from app.services.recordings.physiological_identity_sources import edf_import_channel_role

        raw_labels = tuple(summary.raw_channel_labels or summary.channels)
        units = tuple(getattr(summary, "channel_units", ()))
        if len(raw_labels) == len(units) == len(summary.channels):
            return tuple(
                label for label, raw, kind, unit in zip(summary.channels, raw_labels, summary.channel_types, units, strict=True)
                if edf_import_channel_role(raw, kind, unit) == "eeg"
            )
        return tuple(
            label for label, kind in zip(summary.channels, summary.channel_types)
            if kind.casefold() == "eeg"
        )
    return summary.channels


def _common_input_option(recording):
    """Build the original common-reference candidate from the effective source binding."""
    from app.scientific.contracts.signal_input_identity import evaluate_reference_evidence, parse_signal_columns
    from app.services.recordings.recording_channel_roles import resolve_recording_roles

    if (recording.extension not in {".edf", ".bdf"} or not recording.source_sha256
            or recording.import_acquisition_montage_snapshot_json
            or recording.import_montage_catalogue_snapshot_json
            or recording.import_montage_configuration_snapshot_json):
        return None
    raw_labels = tuple(recording.raw_channel_labels or recording.channels)
    raw_types = tuple(recording.channel_types)
    raw_units = tuple(recording.channel_units)
    if len(raw_units) != len(raw_labels) or len(raw_types) != len(raw_labels):
        return None
    snapshot = json.loads(recording.import_channel_configuration_snapshot_json or "{}")
    roles = resolve_recording_roles(None, recording)
    eeg_role_cols = [i for i, role in enumerate(roles) if role.identity.is_eeg_primary]
    if recording.import_channel_configuration_snapshot_json and recording.import_channel_column_mapping_json:
        labels = imported_source_channel_labels(recording)
        columns = [i for i, kind in enumerate(raw_types) if kind.casefold() == "eeg"]
        if len(set(s.casefold() for s in labels)) != len(labels):
            return None
        mapping_rows = json.loads(recording.import_channel_column_mapping_json)
        native_by_col = {int(item["source_column"]): int(item["native_channel_index"]) for item in mapping_rows}
        if "ImportReview" in snapshot and set(native_by_col) != set(columns):
            return None
        if not set(columns).issubset(native_by_col.keys()):
            return None
    else:
        labels = tuple(recording.channels)
        columns = eeg_role_cols
        if len(set(s.casefold() for s in labels)) != len(labels):
            return None
        native_by_col = {i: i for i in columns}

    if eeg_role_cols != columns:
        return None
    parsed = parse_signal_columns(raw_labels, labels, raw_types, raw_units)
    evidence = evaluate_reference_evidence(parsed, eeg_column_indices=columns, user_declared_shared=False)
    if not evidence.can_confirm_shared_reference:
        return None
    sources, signals = {}, []
    for i in columns:
        name = labels[i]
        sources[name] = {
            "native_channel_index": native_by_col.get(i, i),
            "stream_index": i,
            "unit": "V",
            "kind": "reference",
        }
        signals.append(AcquisitionSignal(name, name, (), "originalhardwarereference"))
    # Display visibility (IsSelectedForDisplay / ShowInReview) never alters the scientific digest.
    digest = hashlib.sha256(json.dumps(
        ["import-common-v2", recording.id, recording.source_sha256, raw_labels,
         raw_units, recording.channel_identities, recording.import_physical_range_overrides_json,
         sources],
        sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    positions = {name: {"enabled": True} for name in sources}
    _materialize_template_positions(positions)
    return AcquisitionSignalView(tuple(signals), {
        "signal_mode": "acquisition_montage", "projection_version": "import-common-v2",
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
        if not recording.import_montage_configuration_snapshot_json:
            option = _common_input_option(recording)
            if option is None or montage_id != option.provenance["montage_id"]:
                raise ValueError("未明确确认当前录音的共同参考，或通道映射已改变")
            return option
        if not recording.import_channel_configuration_snapshot_json or not recording.import_channel_column_mapping_json:
            raise ValueError("recording has no verified channel binding")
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


def imported_montage_catalogue_with_status(recording) -> tuple[tuple[dict[str, object], ...], str, str | None]:
    """Return (catalogue, status, reason) without crashing or silently masking damaged snapshots."""
    if not recording.import_montage_configuration_snapshot_json:
        option = _common_input_option(recording)
        return ((_catalogue_entry(option),) if option else ()), "no_acquisition_catalogue", None
    try:
        return imported_montage_catalogue(recording), "available", None
    except (OSError, KeyError, TypeError, ValueError, AttributeError, json.JSONDecodeError) as exc:
        return (), "damaged", str(exc)


def enrich_imported_recording_summary(summary: RecordingSummary) -> RecordingSummary:
    """Attach enabled raw EEG analysis_channels and validated imported montage_catalogue."""
    if summary.import_channel_configuration_snapshot_json and not summary.import_montage_configuration_snapshot_json:
        snapshot = json.loads(summary.import_channel_configuration_snapshot_json)
        if "ImportReview" in snapshot and summary.import_channel_column_mapping_json:
            from app.scientific.contracts.signal_input_identity import parse_signal_label
            # Rebuild the read model from source facts and edits, including pre-correction snapshots.
            structures = snapshot.get("SignalStructures")
            for ch in snapshot["Channels"]:
                col = ch["NativeChannelIndex"]
                if type(col) is not int or not 0 <= col < len(summary.raw_channel_labels):
                    return replace(summary, analysis_channels=(), montage_catalogue=())
                parsed = parse_signal_label(summary.raw_channel_labels[col], edited_electrode=ch["ElectrodeLabel"],
                                            unit=summary.channel_units[col] if summary.channel_units else "uV")
                ch["ExpectedKind"] = 2 if parsed.structure == "bipolar" else 1
                if isinstance(structures, list) and col < len(structures):
                    structures[col] = parsed.source_structure(col)
            summary = replace(summary, import_channel_configuration_snapshot_json=json.dumps(snapshot))
    try:
        analysis_channels = resolve_imported_analysis_channels(summary)
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        analysis_channels = ()
    enriched = replace(summary, analysis_channels=analysis_channels)
    catalogue, _, _ = imported_montage_catalogue_with_status(enriched)
    return replace(enriched, montage_catalogue=catalogue)
