"""Pure identity values shared by signal inputs, metadata and spatial analysis."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

PRIMARY_TYPES = ("eeg", "dedicated_eog", "ecg", "emg", "stim", "unconfirmed")
SITES_BY_PRIMARY_TYPE: dict[str, frozenset[str]] = {
    "dedicated_eog": frozenset({"left_eye", "right_eye"}),
    "emg": frozenset({"chin", "limb_left", "limb_right"}),
}
SECONDARY_USES_BY_PRIMARY_TYPE: dict[str, frozenset[str]] = {
    "eeg": frozenset({"eog_proxy"}),
}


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
