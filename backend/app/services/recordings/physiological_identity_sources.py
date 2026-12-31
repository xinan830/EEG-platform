"""Imported EDF/BDF source identity resolution and export-reimport validation helpers."""
from __future__ import annotations

from functools import lru_cache
import json
import re
from typing import Any, Mapping, Sequence

from app.scientific.contracts.signal_input_identity import (
    is_trigger_channel,
    parse_signal_label,
    standard_eeg_sites,
)
from app.scientific.primitives import canonical_channel_key
from app.services.recordings.physiological_channel_identity import (
    UNCONFIRMED_IDENTITY,
    VOLTAGE_UNITS,
    PhysiologicalIdentity,
    ResolvedChannelRole,
    parse_physiological_identity,
)

_EOG_RE = re.compile(r"^(?:EOG|LEOG|REOG|HEOG|VEOG|LOC|ROC)(?:[\s_-].*|\d.*|$)", re.IGNORECASE)
_ECG_RE = re.compile(r"^(?:ECG|EKG)(?:[\s_-].*|\d.*|$)", re.IGNORECASE)
_EMG_RE = re.compile(r"^(?:EMG|CHIN|SUBMENTAL|LEG|TIB)(?:[\s_-].*|\d.*|$)", re.IGNORECASE)
_NON_EEG_AUX_RE = re.compile(
    r"^(?:AUX|TRIG|TRIGGER|STATUS|GND|GROUND|REF|SPO2|HR|PULSE|RESP|SNORE|FLOW|PLETH)(?:[\s_-].*|\d.*|$)",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _standard_eeg_sites() -> frozenset[str]:
    """Recognize standard 10-20 and high-density sites without fitting a scalp projection."""
    return standard_eeg_sites()


def _is_standard_eeg_label(label: str) -> bool:
    parsed = parse_signal_label(label, native_type="eeg", unit="uV")
    return parsed.structure in {"unipolar", "bipolar"} and parsed.physiological_type == "eeg"


def _edf_label_role(label: str, native_type: str) -> str:
    if is_trigger_channel(label, native_type):
        return "stim"
    cleaned = str(label).strip()
    prefix, _, name = cleaned.partition(" ")
    if native_type == "eeg" and prefix.upper() in {"EOG", "ECG", "EMG"} and name.strip():
        return prefix.lower()
    if native_type in {"eog", "dedicated_eog", "ecg", "emg"}:
        return native_type
    if _EOG_RE.match(cleaned) or _EOG_RE.match(canonical_channel_key(cleaned)):
        return "eog"
    if _ECG_RE.match(cleaned) or _ECG_RE.match(canonical_channel_key(cleaned)):
        return "ecg"
    if _EMG_RE.match(cleaned) or _EMG_RE.match(canonical_channel_key(cleaned)):
        return "emg"
    if _NON_EEG_AUX_RE.match(cleaned) or _NON_EEG_AUX_RE.match(canonical_channel_key(cleaned)):
        return "auxiliary"
    parsed = parse_signal_label(cleaned, native_type=native_type, unit="uV")
    if parsed.physiological_type in {"eog", "dedicated_eog", "ecg", "emg"}:
        return parsed.physiological_type
    if native_type == "eeg" and parsed.structure in {"unipolar", "bipolar"} and parsed.physiological_type == "eeg":
        return "eeg"
    return "auxiliary" if parsed.structure == "auxiliary" else "unconfirmed"


def edf_auxiliary_type(label: str, native_type: str) -> str:
    """Classify the physiological type of an EDF/BDF label."""
    role = _edf_label_role(label, native_type)
    return "unconfirmed" if role == "auxiliary" else role


def edf_import_channel_role(label: str, native_type: str, unit: str) -> str:
    """Resolve the default import role without treating the reader's EEG placeholder as evidence."""
    role = _edf_label_role(label, native_type)
    if role not in {"auxiliary", "stim"} and unit not in VOLTAGE_UNITS:
        return "unconfirmed" if unit.strip().casefold() in {"", "unknown", "n/a"} else "auxiliary"
    return role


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
        if identity.primary_type not in {"unconfirmed", "stim"} and (column >= len(units) or units[column] not in VOLTAGE_UNITS):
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
    has_duplicate_raw_labels = len({name.casefold() for name in raw_labels}) != len(raw_labels)
    if has_duplicate_raw_labels and any(col is None for col, _ in overrides.values()):
        raise ValueError("CHANNEL_IDENTITY_INVALID: 原始电压源通道名称重复")

    base_identities: list[tuple[PhysiologicalIdentity, str]] = []
    for label, kind, unit in zip(raw_labels, raw_types, raw_units, strict=True):
        if unit not in VOLTAGE_UNITS:
            base_identities.append((UNCONFIRMED_IDENTITY, "unconfirmed"))
        else:
            native_kind = str(kind).strip().casefold()
            folded = edf_import_channel_role(label, native_kind, unit)
            if folded in {"eeg", "eog", "dedicated_eog", "ecg", "emg"}:
                ident = parse_physiological_identity(folded, channel_name=label, allow_legacy_eog=True)
                if folded == "emg" and ("chin" in label.casefold() or "submental" in label.casefold()):
                    ident = PhysiologicalIdentity("emg", "chin")
                src = "recorded_metadata" if (native_kind in {"eog", "dedicated_eog", "ecg", "emg"} or folded == "eeg") else "inferred_from_label"
                base_identities.append((ident, src))
            else:
                base_identities.append((UNCONFIRMED_IDENTITY, "unconfirmed"))

    snapshot = json.loads(recording.import_channel_configuration_snapshot_json or "{}")
    # A validated column binding resolves anonymous export labels (CH0001, ...).
    # Per-column physiological identities and user corrections below take precedence.
    configured = {row["NativeChannelIndex"]: row for row in snapshot.get("Channels", [])
                  if isinstance(row, dict) and "NativeChannelIndex" in row}
    geometry = snapshot.get("ElectrodeGeometry") or {}
    bound_sites = {(site["native_channel_index"], site["label"].strip().casefold())
                   for site in geometry.get("electrodes", [])}
    for binding in json.loads(getattr(recording, "import_channel_column_mapping_json", None) or "[]"):
        col = binding["source_column"]
        entry = configured.get(binding["native_channel_index"])
        if entry is None or not 0 <= col < len(raw_labels) or raw_units[col] not in VOLTAGE_UNITS:
            continue
        explicit = entry.get("PhysiologicalIdentity")
        label = str(entry.get("ElectrodeLabel") or "").strip()
        if explicit is not None:
            ident = parse_physiological_identity(explicit, channel_name=raw_labels[col])
        elif label and entry.get("ExpectedKind") in (1, 2) and base_identities[col][0].primary_type == "unconfirmed":
            if any(pattern.match(canonical_channel_key(name)) for name in (raw_labels[col], label)
                   for pattern in (_NON_EEG_AUX_RE, _EOG_RE, _ECG_RE, _EMG_RE)):
                continue
            if edf_auxiliary_type(label, "eeg") != "eeg" and (
                    binding["native_channel_index"], label.casefold()) not in bound_sites:
                continue
            ident = parse_physiological_identity("eeg", channel_name=label)
        else:
            continue
        base_identities[col] = (ident, "import_snapshot")
    for item in validated_import_identities_v2(snapshot, raw_labels, raw_units):
        ident = item["identity"]
        base_identities[item["SourceColumn"]] = (ident, "unconfirmed" if ident.primary_type == "unconfirmed" else "import_snapshot")

    valid_names = {label.casefold(): idx for idx, label in enumerate(raw_labels)}
    overrides_by_col: dict[int, PhysiologicalIdentity] = {}
    for folded_name, (col, ident) in overrides.items():
        if col is not None:
            if not (0 <= col < len(raw_labels)) or raw_labels[col].casefold() != folded_name:
                raise ValueError("CHANNEL_IDENTITY_INVALID: 已保存通道身份与源列不匹配")
            overrides_by_col[col] = ident
        elif folded_name not in valid_names:
            raise ValueError("CHANNEL_IDENTITY_INVALID: 已保存通道身份与源列不匹配")
        else:
            overrides_by_col[valid_names[folded_name]] = ident

    resolved: list[ResolvedChannelRole] = []
    for col, (label, unit, (base_id, base_src)) in enumerate(zip(raw_labels, raw_units, base_identities, strict=True)):
        if is_trigger_channel(label, raw_types[col]):
            resolved.append(ResolvedChannelRole(f"column:{col}", col, label, unit, PhysiologicalIdentity("stim"), "recorded_metadata"))
            continue
        override_ident = overrides_by_col.get(col)
        if override_ident is not None:
            resolved.append(ResolvedChannelRole(f"column:{col}", col, label, unit, override_ident, "user_confirmed"))
        else:
            resolved.append(ResolvedChannelRole(f"column:{col}", col, label, unit, base_id, base_src))
    return tuple(resolved)
