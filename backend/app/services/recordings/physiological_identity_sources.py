"""Imported EDF/BDF source identity resolution and export-reimport validation helpers."""
from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from app.services.recordings.physiological_channel_identity import (
    UNCONFIRMED_IDENTITY,
    VOLTAGE_UNITS,
    PhysiologicalIdentity,
    ResolvedChannelRole,
    parse_physiological_identity,
)


def edf_auxiliary_type(label: str, native_type: str) -> str:
    """Keep the source label intact while reading a declared physiological type prefix."""
    prefix, _, name = label.partition(" ")
    if native_type == "eeg" and prefix.upper() in {"EOG", "ECG", "EMG"} and name.strip():
        return prefix.lower()
    return native_type


def validated_import_identities_v2(
    snapshot: object, labels: Sequence[str], units: Sequence[str]
) -> list[dict[str, Any]]:
    """Validate import-time PhysiologicalIdentities (supports both v1 string and v2 structured fields)."""
    if not isinstance(snapshot, dict):
        raise ValueError("CHANNEL_IDENTITY_INVALID: 导入通道身份快照格式无效")
    entries = snapshot.get("PhysiologicalIdentities", [])
    if not isinstance(entries, list) or any(not isinstance(row, dict) for row in entries):
        raise ValueError("CHANNEL_IDENTITY_INVALID: 导入通道身份格式无效")
    seen: set[int] = set()
    normalized: list[dict[str, Any]] = []
    for row in entries:
        column = row.get("SourceColumn")
        if type(column) is not int or column in seen or not 0 <= column < len(labels):
            raise ValueError("CHANNEL_IDENTITY_INVALID: 导入通道身份列索引无效或重复")
        raw_identity = row if ("primary_type" in row or "PrimaryType" in row) else row.get("Identity")
        identity = parse_physiological_identity(
            raw_identity, channel_name=labels[column], allow_legacy_eog=True
        )
        if identity.primary_type != "unconfirmed" and (column >= len(units) or units[column] not in VOLTAGE_UNITS):
            raise ValueError("CHANNEL_IDENTITY_INVALID: 非电压通道不能设为已确认生理身份")
        seen.add(column)
        normalized.append({"SourceColumn": column, "identity": identity})
    return normalized


def parse_export_channel_identities(
    channels: Sequence[Mapping[str, Any]],
    labels: Sequence[str],
) -> list[dict[str, Any]]:
    """Parse export_channel_identity_json entries (structured or legacy string) into snapshot PhysiologicalIdentities."""
    identities: list[dict[str, Any]] = []
    for column, item in enumerate(channels):
        if not isinstance(item, Mapping) or str(item.get("export_label", "")).strip().casefold() != labels[column].strip().casefold():
            raise ValueError("RECORDING_EXPORT_METADATA_MISMATCH: 导出通道身份与源列不符。")
        raw_role = item.get("physiological_identity")
        if raw_role is not None:
            identity = parse_physiological_identity(raw_role, channel_name=labels[column], allow_legacy_eog=True)
            identities.append({
                "SourceColumn": column,
                "Identity": "eog" if identity.primary_type == "dedicated_eog" and identity.site is None and not identity.secondary_uses else identity.primary_type,
                "primary_type": identity.primary_type,
                "site": identity.site,
                "secondary_uses": list(identity.secondary_uses),
            })
    return identities


def resolve_edf_roles(
    recording: Any,
    overrides: Mapping[str, tuple[int | None, PhysiologicalIdentity]],
) -> tuple[ResolvedChannelRole, ...]:
    """Resolve physiological roles for imported EDF/BDF recordings in raw source order."""
    raw_labels = tuple(recording.raw_channel_labels or recording.channels)
    raw_types = tuple(recording.channel_types) if len(recording.channel_types) == len(raw_labels) else ("eeg",) * len(raw_labels)
    raw_units = tuple(recording.channel_units) if len(recording.channel_units) == len(raw_labels) else ("uV",) * len(raw_labels)
    if len({name.casefold() for name in raw_labels}) != len(raw_labels):
        raise ValueError("CHANNEL_IDENTITY_INVALID: 原始电压源通道名称重复")

    base_identities: list[tuple[PhysiologicalIdentity, str]] = []
    for label, kind, unit in zip(raw_labels, raw_types, raw_units, strict=True):
        if unit not in VOLTAGE_UNITS:
            base_identities.append((UNCONFIRMED_IDENTITY, "unconfirmed"))
        else:
            folded = edf_auxiliary_type(label, str(kind).strip().casefold())
            if folded in {"eeg", "eog", "dedicated_eog", "ecg", "emg"}:
                ident = parse_physiological_identity(folded, channel_name=label, allow_legacy_eog=True)
                if folded == "emg" and " ".join(label.casefold().split()) in {"emg chin", "emg submental"}:
                    ident = PhysiologicalIdentity("emg", "chin")
                base_identities.append((ident, "recorded_metadata"))
            else:
                base_identities.append((UNCONFIRMED_IDENTITY, "unconfirmed"))

    snapshot = json.loads(recording.import_channel_configuration_snapshot_json or "{}")
    for item in validated_import_identities_v2(snapshot, raw_labels, raw_units):
        ident = item["identity"]
        base_identities[item["SourceColumn"]] = (ident, "unconfirmed" if ident.primary_type == "unconfirmed" else "recorded_metadata")

    valid_names = {label.casefold(): idx for idx, label in enumerate(raw_labels)}
    for folded_name, (col, _) in overrides.items():
        if folded_name not in valid_names or (col is not None and col != valid_names[folded_name]):
            raise ValueError("CHANNEL_IDENTITY_INVALID: 已保存通道身份与源列不匹配")

    resolved: list[ResolvedChannelRole] = []
    for col, (label, unit, (base_id, base_src)) in enumerate(zip(raw_labels, raw_units, base_identities, strict=True)):
        override = overrides.get(label.casefold())
        if override is not None:
            resolved.append(ResolvedChannelRole(f"column:{col}", col, label, unit, override[1], "user_confirmed"))
        else:
            resolved.append(ResolvedChannelRole(f"column:{col}", col, label, unit, base_id, base_src))
    return tuple(resolved)
