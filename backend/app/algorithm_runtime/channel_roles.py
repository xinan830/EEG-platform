"""Shared algorithm-runtime physiological role resolution contract."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from app.services.recordings.physiological_channel_identity import ResolvedChannelRole


@dataclass(frozen=True)
class PhysiologicalRoleSelection:
    """Resolved channel names and provenance for one requested physiological role."""

    requested_role: str
    channel_names: tuple[str, ...]
    resolved_roles: tuple[ResolvedChannelRole, ...]
    role_fingerprint: str | None


def resolve_requested_physiological_roles(
    resolved_roles: Sequence[ResolvedChannelRole],
    requested_roles: Sequence[str],
    *,
    role_fingerprint: str | None = None,
) -> dict[str, PhysiologicalRoleSelection]:
    """Resolve EEG or auxiliary roles from recording-bound identities without name guessing.

    Raises ValueError with a structured unavailability code identifying the missing/unconfirmed role
    and affected source channels when a required role cannot be satisfied.
    """
    selections: dict[str, PhysiologicalRoleSelection] = {}
    unconfirmed = [role.name for role in resolved_roles if role.identity.primary_type == "unconfirmed"]
    for raw_role in requested_roles:
        role_key = str(raw_role).strip().casefold()
        if role_key == "eeg":
            matched = tuple(r for r in resolved_roles if r.identity.is_eeg_primary)
        elif role_key in {"dedicated_eog", "eog"}:
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "dedicated_eog")
        elif role_key == "eog_left":
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "dedicated_eog" and r.identity.site == "left_eye")
        elif role_key == "eog_right":
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "dedicated_eog" and r.identity.site == "right_eye")
        elif role_key == "eog_proxy":
            matched = tuple(r for r in resolved_roles if r.identity.is_eog_proxy)
        elif role_key == "ecg":
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "ecg")
        elif role_key == "emg":
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "emg")
        elif role_key in {"chin_emg", "emg_chin"}:
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "emg" and r.identity.site == "chin")
        elif role_key in {"limb_left_emg", "emg_limb_left"}:
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "emg" and r.identity.site == "limb_left")
        elif role_key in {"limb_right_emg", "emg_limb_right"}:
            matched = tuple(r for r in resolved_roles if r.identity.primary_type == "emg" and r.identity.site == "limb_right")
        else:
            raise ValueError(f"PHYSIOLOGICAL_ROLE_UNSUPPORTED: 不支持的生理通道角色请求 {raw_role!r}")

        if not matched:
            detail = f"（未确认通道：{', '.join(unconfirmed)}）" if unconfirmed else ""
            raise ValueError(
                f"PHYSIOLOGICAL_ROLE_UNAVAILABLE: 算法所需的生理通道角色 {raw_role!r} 不可用或未确认{detail}"
            )
        selections[role_key] = PhysiologicalRoleSelection(
            requested_role=role_key,
            channel_names=tuple(r.name for r in matched),
            resolved_roles=matched,
            role_fingerprint=role_fingerprint,
        )
    return selections
