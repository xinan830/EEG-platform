"""Canonical physiological channel identity schema, validation, sidecar v1/v2, and shared resolver."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

PRIMARY_TYPES = ("eeg", "dedicated_eog", "ecg", "emg", "unconfirmed")
SITES_BY_PRIMARY_TYPE: dict[str, frozenset[str]] = {
    "dedicated_eog": frozenset({"left_eye", "right_eye"}),
    "emg": frozenset({"chin", "limb_left", "limb_right"}),
}
SECONDARY_USES_BY_PRIMARY_TYPE: dict[str, frozenset[str]] = {
    "eeg": frozenset({"eog_proxy"}),
}
PHYSIOLOGICAL_ANALOG_KINDS = frozenset({"1", "2", "reference", "bipolar"})
NON_PHYSIOLOGICAL_KINDS = frozenset({
    "0", "3", "4", "5", "6", "7", "8", "9",
    "unknown", "trigger", "samplecounter", "impedancereference", "impedanceground",
    "accelerometer", "gyroscope", "magnetometer",
})
VOLTAGE_UNITS = frozenset({"V", "mV", "uV", "µV", "μV", "\x83\xcaV"})
SIDECAR_SCHEMA_V1 = "recording-channel-identities-v1"
SIDECAR_SCHEMA_V2 = "recording-channel-identities-v2"


@dataclass(frozen=True)
class PhysiologicalIdentity:
    """Structured physiological signal type, optional anatomical site, and compatible secondary uses."""

    primary_type: str
    site: str | None = None
    secondary_uses: tuple[str, ...] = ()

    @property
    def is_default_eeg(self) -> bool:
        return self.primary_type == "eeg" and self.site is None and not self.secondary_uses

    @property
    def is_eeg_primary(self) -> bool:
        return self.primary_type == "eeg"

    @property
    def is_dedicated_auxiliary(self) -> bool:
        return self.primary_type in {"dedicated_eog", "ecg", "emg"}

    @property
    def is_eog_proxy(self) -> bool:
        return self.primary_type == "eeg" and "eog_proxy" in self.secondary_uses

    def to_dict(self) -> dict[str, Any]:
        return {
            "primary_type": self.primary_type,
            "site": self.site,
            "secondary_uses": list(self.secondary_uses),
        }

    def canonical_tuple(self) -> tuple[str, str | None, tuple[str, ...]]:
        return (self.primary_type, self.site, self.secondary_uses)


DEFAULT_EEG_IDENTITY = PhysiologicalIdentity("eeg", None, ())
UNCONFIRMED_IDENTITY = PhysiologicalIdentity("unconfirmed", None, ())


@dataclass(frozen=True)
class ResolvedChannelRole:
    """Resolved physiological identity bound to one immutable source channel."""

    source_key: str
    source_column: int
    name: str
    unit: str
    identity: PhysiologicalIdentity
    identity_source: str


def _channel_label(channel_name: str) -> str:
    return channel_name or "<unknown>"


def parse_physiological_identity(
    raw: object,
    *,
    channel_name: str = "",
    allow_legacy_eog: bool = True,
    default_if_none: PhysiologicalIdentity = DEFAULT_EEG_IDENTITY,
) -> PhysiologicalIdentity:
    """Validate and normalize a structured or legacy physiological identity value."""
    if raw is None:
        return default_if_none
    if isinstance(raw, PhysiologicalIdentity):
        return _validate_identity_fields(raw.primary_type, raw.site, raw.secondary_uses, channel_name)
    if isinstance(raw, str):
        text = raw.strip().casefold()
        if allow_legacy_eog and text == "eog":
            text = "dedicated_eog"
        return _validate_identity_fields(text, None, (), channel_name)
    if isinstance(raw, Mapping):
        primary_raw = raw.get("primary_type", raw.get("PrimaryType"))
        if not isinstance(primary_raw, str):
            raise ValueError(f"CHANNEL_IDENTITY_INVALID: 通道 {_channel_label(channel_name)} 缺少有效的主生理类型")
        primary = primary_raw.strip().casefold()
        if allow_legacy_eog and primary == "eog":
            primary = "dedicated_eog"
        site_raw = raw.get("site", raw.get("Site"))
        if site_raw is not None and not isinstance(site_raw, str):
            raise ValueError(f"CHANNEL_IDENTITY_INVALID: 通道 {_channel_label(channel_name)} 的解剖部位格式无效")
        site = site_raw.strip().casefold() if isinstance(site_raw, str) and site_raw.strip() else None
        uses_raw = raw.get("secondary_uses", raw.get("SecondaryUses"))
        if uses_raw is None:
            uses: tuple[str, ...] = ()
        elif isinstance(uses_raw, (list, tuple)) and all(isinstance(item, str) for item in uses_raw):
            uses = tuple(sorted({item.strip().casefold() for item in uses_raw if item.strip()}))
        else:
            raise ValueError(f"CHANNEL_IDENTITY_INVALID: 通道 {_channel_label(channel_name)} 的兼任用途格式无效")
        return _validate_identity_fields(primary, site, uses, channel_name)
    raise ValueError(f"CHANNEL_IDENTITY_INVALID: 通道 {_channel_label(channel_name)} 的生理身份格式无效")


def _validate_identity_fields(
    primary_type: str,
    site: str | None,
    secondary_uses: tuple[str, ...],
    channel_name: str,
) -> PhysiologicalIdentity:
    label = _channel_label(channel_name)
    if primary_type not in PRIMARY_TYPES:
        raise ValueError(f"CHANNEL_IDENTITY_INVALID: 通道 {label} 的主生理类型 {primary_type!r} 无效")
    if site is not None:
        allowed_sites = SITES_BY_PRIMARY_TYPE.get(primary_type, frozenset())
        if site not in allowed_sites:
            raise ValueError(
                f"CHANNEL_IDENTITY_INVALID: 通道 {label} 的部位 {site!r} 与主类型 {primary_type} 不兼容"
            )
    if secondary_uses:
        allowed_uses = SECONDARY_USES_BY_PRIMARY_TYPE.get(primary_type, frozenset())
        invalid = [use for use in secondary_uses if use not in allowed_uses]
        if invalid:
            raise ValueError(
                f"CHANNEL_IDENTITY_INVALID: 通道 {label} 的兼任用途 {invalid} 与主类型 {primary_type} 不兼容"
            )
    return PhysiologicalIdentity(primary_type=primary_type, site=site, secondary_uses=secondary_uses)


def is_physiological_analog_kind(kind: object) -> bool:
    """Return True only when hardware kind explicitly declares Reference or Bipolar physiological input."""
    return str(kind).strip().casefold() in PHYSIOLOGICAL_ANALOG_KINDS


def is_known_non_physiological_kind(kind: object) -> bool:
    return str(kind).strip().casefold() in NON_PHYSIOLOGICAL_KINDS


def _field(mapping: Mapping[str, Any], name: str, default: Any = None) -> Any:
    if name in mapping:
        return mapping[name]
    folded = name.casefold()
    for key, value in mapping.items():
        if str(key).casefold() == folded:
            return value
    return default


def validate_wpf_identity_snapshot(manifest: Mapping[str, Any]) -> dict[int, PhysiologicalIdentity] | None:
    """Validate HardwareConfiguration.channel_configuration_snapshot_json against manifest.Channels.

    Returns None when the recording predates channel_configuration_snapshot_json (legacy .wpf fallback).
    When present, validates alignment by NativeChannelIndex against physiological analog inputs without
    requiring 1:1 count equality with trigger/counter/impedance/motion rows.
    """
    hardware = _field(manifest, "HardwareConfiguration") or {}
    if not isinstance(hardware, Mapping):
        raise ValueError("CHANNEL_IDENTITY_MISMATCH: 硬件配置格式无效")
    raw_snapshot = _field(hardware, "channel_configuration_snapshot_json")
    if raw_snapshot is None or (isinstance(raw_snapshot, str) and not raw_snapshot.strip()):
        return None
    try:
        snapshot = json.loads(raw_snapshot) if isinstance(raw_snapshot, str) else raw_snapshot
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("CHANNEL_IDENTITY_MISMATCH: 通道配置快照 JSON 无法解析") from exc
    if not isinstance(snapshot, Mapping):
        raise ValueError("CHANNEL_IDENTITY_MISMATCH: 通道配置快照必须为对象")
    configured = _field(snapshot, "Channels")
    if not isinstance(configured, list) or not configured or any(not isinstance(item, Mapping) for item in configured):
        raise ValueError("CHANNEL_IDENTITY_MISMATCH: 通道配置快照缺少通道表")

    manifest_channels = _field(manifest, "Channels")
    if not isinstance(manifest_channels, list) or not manifest_channels:
        raise ValueError("CHANNEL_IDENTITY_MISMATCH: 录音清单缺少通道表")

    manifest_by_native: dict[int, Mapping[str, Any]] = {}
    required_physiological_natives: list[int] = []
    for row in sorted(manifest_channels, key=lambda item: int(_field(item, "StreamIndex", 0))):
        kind = _field(row, "Kind")
        native = _field(row, "NativeChannelIndex")
        is_phys = is_physiological_analog_kind(kind)
        if is_phys and type(native) is not int:
            raise ValueError("CHANNEL_IDENTITY_MISMATCH: 生理通道缺少 NativeChannelIndex 绑定")
        if type(native) is int:
            if native in manifest_by_native:
                raise ValueError(f"CHANNEL_IDENTITY_MISMATCH: 录音清单存在重复 NativeChannelIndex {native}")
            manifest_by_native[native] = row
            if is_phys:
                required_physiological_natives.append(native)

    identities_by_native: dict[int, PhysiologicalIdentity] = {}
    snapshot_order: list[int] = []
    for entry in configured:
        native = _field(entry, "NativeChannelIndex")
        expected_kind = _field(entry, "ExpectedKind")
        label = str(_field(entry, "ElectrodeLabel") or "").strip()
        if type(native) is not int or native < 0 or native in identities_by_native:
            raise ValueError("CHANNEL_IDENTITY_MISMATCH: 快照存在无效或重复 NativeChannelIndex")
        if not is_physiological_analog_kind(expected_kind):
            raise ValueError(f"CHANNEL_IDENTITY_MISMATCH: 非生理通道 {native} 不能配置生理身份")
        manifest_row = manifest_by_native.get(native)
        if manifest_row is None:
            raise ValueError(f"CHANNEL_IDENTITY_MISMATCH: 快照通道 {native} 在录音清单中不存在")
        manifest_kind = _field(manifest_row, "Kind")
        if is_known_non_physiological_kind(manifest_kind) or str(_field(manifest_row, "Unit") or "") != "V":
            raise ValueError(f"CHANNEL_IDENTITY_MISMATCH: 通道 {native} 不是声明的电压生理输入")
        if is_physiological_analog_kind(manifest_kind) and _kind_group(manifest_kind) != _kind_group(expected_kind):
            raise ValueError(f"CHANNEL_IDENTITY_MISMATCH: 通道 {native} 的采集类型与快照不一致")
        manifest_label = str(_field(manifest_row, "Label") or "").strip()
        if label and manifest_label and label.casefold() != manifest_label.casefold():
            raise ValueError(f"CHANNEL_IDENTITY_MISMATCH: 通道 {native} 标签与快照不一致")
        raw_identity = _field(entry, "PhysiologicalIdentity")
        identities_by_native[native] = parse_physiological_identity(
            raw_identity, channel_name=label or manifest_label or str(native), allow_legacy_eog=True
        )
        snapshot_order.append(native)

    missing = [native for native in required_physiological_natives if native not in identities_by_native]
    if missing:
        raise ValueError(f"CHANNEL_IDENTITY_MISMATCH: 快照缺少生理通道 {missing}")
    if required_physiological_natives and [
        n for n in snapshot_order if n in required_physiological_natives
    ] != required_physiological_natives:
        raise ValueError("CHANNEL_IDENTITY_MISMATCH: 快照通道顺序与录音原生流顺序不一致")
    return identities_by_native


def _kind_group(kind: object) -> str:
    text = str(kind).strip().casefold()
    if text in {"1", "reference"}:
        return "reference"
    if text in {"2", "bipolar"}:
        return "bipolar"
    return text


def read_identity_sidecar(path: Path, expected_source_sha256: str | None) -> tuple[tuple[object, ...], ...]:
    """Read v1 (read-only compat) or v2 channel-identity sidecar without modifying the file."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("source_sha256") != expected_source_sha256:
        raise ValueError("CHANNEL_IDENTITY_INVALID: 通道身份记录损坏或与录音源不符")
    schema = payload.get("schema_version")
    rows = payload.get("channels")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("CHANNEL_IDENTITY_INVALID: 通道身份记录格式无效")

    parsed: list[tuple[object, ...]] = []
    seen_names: set[str] = set()
    seen_columns: set[int] = set()
    if schema == SIDECAR_SCHEMA_V1:
        for row in rows:
            name = row.get("name")
            if not isinstance(name, str) or not name.strip() or name.casefold() in seen_names:
                raise ValueError("CHANNEL_IDENTITY_INVALID: 通道名称无效或重复")
            seen_names.add(name.casefold())
            identity = parse_physiological_identity(row.get("identity"), channel_name=name, allow_legacy_eog=True)
            parsed.append((None, name, identity.primary_type, identity.site, identity.secondary_uses))
        return tuple(parsed)
    if schema == SIDECAR_SCHEMA_V2:
        for row in rows:
            name = row.get("name")
            col = row.get("source_column")
            if (not isinstance(name, str) or not name.strip() or name.casefold() in seen_names
                    or type(col) is not int or col < 0 or col in seen_columns):
                raise ValueError("CHANNEL_IDENTITY_INVALID: 通道名称或源列索引无效")
            seen_names.add(name.casefold())
            seen_columns.add(col)
            identity = parse_physiological_identity(row, channel_name=name, allow_legacy_eog=False)
            parsed.append((col, name, identity.primary_type, identity.site, identity.secondary_uses))
        return tuple(parsed)
    raise ValueError("CHANNEL_IDENTITY_INVALID: 不支持的通道身份版本")


def identity_from_stored_tuple(entry: tuple[object, ...]) -> tuple[int | None, str, PhysiologicalIdentity]:
    """Decode either v1 2-tuple or v2 5-tuple stored on RecordingSummary.channel_identities."""
    if len(entry) == 2:
        name, role = str(entry[0]), entry[1]
        return None, name, parse_physiological_identity(role, channel_name=name, allow_legacy_eog=True)
    if len(entry) == 5:
        col, name, primary_type, site, uses = entry
        col_val = col if type(col) is int else None
        uses_tuple = tuple(str(u) for u in uses) if isinstance(uses, (tuple, list)) else ()
        return col_val, str(name), PhysiologicalIdentity(str(primary_type), str(site) if site else None, uses_tuple)
    raise ValueError("CHANNEL_IDENTITY_INVALID: 内部通道身份条目格式无效")


    return hashlib.sha256(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def compute_role_fingerprint(
    resolved: Sequence[ResolvedChannelRole],
    *,
    has_explicit_overrides: bool,
) -> str | None:
    """Compute a deterministic digest including primary type, site, secondary uses, and ordered source mapping."""
    if not has_explicit_overrides and all(item.identity.is_default_eeg for item in resolved):
        return None
    payload = [
        [
            item.source_key,
            item.name.casefold(),
            item.identity.primary_type,
            item.identity.site,
            list(item.identity.secondary_uses),
        ]
        for item in resolved
    ]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def build_v2_sidecar_payload(source_sha256: str | None, stored_tuples: Sequence[tuple[object, ...]]) -> dict[str, Any]:
    channels = []
    for entry in stored_tuples:
        col, name, ident = identity_from_stored_tuple(entry)
        channels.append({
            "source_column": int(col or 0),
            "name": name,
            "primary_type": ident.primary_type,
            "site": ident.site,
            "secondary_uses": list(ident.secondary_uses),
        })
    channels.sort(key=lambda item: item["source_column"])
    return {"schema_version": SIDECAR_SCHEMA_V2, "source_sha256": source_sha256, "channels": channels}
