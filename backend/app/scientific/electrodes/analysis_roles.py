"""Formula-verified roles for new modules; published IAPF selection stays frozen."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import json
from typing import Any

import numpy as np

from .common_reference import common_channel_sites
from .roles import canonical_electrode_role


@dataclass(frozen=True)
class VirtualOz:
    o1: str
    o2: str

    def __post_init__(self) -> None:
        if not self.o1.strip() or not self.o2.strip() or self.o1.casefold() == self.o2.casefold():
            raise ValueError("VIRTUAL_OZ_INVALID_SOURCES: Oz requires distinct O1 and O2 sources")

    @property
    def name(self) -> str:
        return f"virtual_Oz({self.o1}+{self.o2})"

    def evidence(self) -> dict[str, Any]:
        return {"applied": True, "source": "virtual_o1_o2_mean",
                "source_channels": [self.o1, self.o2], "output_channel": self.name}

    def synthesize(self, values_v: np.ndarray, channel_names: Sequence[str]) -> np.ndarray:
        """Mean of synchronous, same-reference voltages at the caller's processing stage."""
        values = np.asarray(values_v, dtype=np.float64)
        if values.ndim != 2 or values.shape[1] != len(channel_names):
            raise ValueError("VIRTUAL_OZ_INVALID_SHAPE: samples and channel names must align")
        lookup = {name.casefold(): index for index, name in enumerate(channel_names)}
        try:
            return 0.5 * (values[:, lookup[self.o1.casefold()]] + values[:, lookup[self.o2.casefold()]])
        except KeyError as exc:
            raise ValueError("VIRTUAL_OZ_SOURCE_MISSING: O1 or O2 is unavailable") from exc


@dataclass(frozen=True)
class ElectrodeRolePlan:
    roles: tuple[str, ...]
    channels: tuple[str, ...]
    source_channels: tuple[str, ...]
    reference_identity: str
    validation: str
    virtual_oz: VirtualOz | None = None

    def evidence(self) -> dict[str, Any]:
        return {"validation": self.validation, "reference_identity": self.reference_identity,
                "role_channels": dict(zip(self.roles, self.channels, strict=True)),
                "source_channels": list(self.source_channels),
                "virtual_oz": self.virtual_oz.evidence() if self.virtual_oz else
                    {"applied": False, "source": None, "source_channels": []}}


def resolve_electrode_roles(
    available_channels: Sequence[str], roles: Sequence[str], *,
    formulas: Sequence[dict[str, Any]] | None = None, hardware_reference: Any = None,
) -> ElectrodeRolePlan:
    """Choose a complete same-reference group; physical Oz wins over virtual Oz."""
    requested = tuple(roles)
    if not requested or len(set(requested)) != len(requested):
        raise ValueError("ELECTRODE_ROLES_INVALID: required roles must be nonempty and unique")
    available = tuple(available_channels)
    if len({name.casefold() for name in available}) != len(available):
        raise ValueError("ELECTRODE_ROLES_INVALID: duplicate channel names")
    formula_rows = tuple(formulas or ())
    shared = common_channel_sites(formula_rows)
    by_name = {str(row.get("name", "")).strip().casefold(): row for row in formula_rows}
    if len(by_name) != len(formula_rows):
        raise ValueError("ELECTRODE_FORMULAS_INVALID: duplicate formula names")
    groups: dict[str, dict[str, str]] = {}
    duplicate_roles: dict[str, set[str]] = {}
    hardware_key = json.dumps(hardware_reference, sort_keys=True, ensure_ascii=False)
    for channel in available:
        if formula_rows:
            row = by_name.get(channel.casefold())
            if row is None:
                continue
            role, _ = canonical_electrode_role(str(row.get("positive", "")))
            kind = str(row.get("negative_kind", "")).casefold()
            negatives = tuple(sorted(str(item).strip().casefold() for item in row.get("negative_labels") or ()))
            if kind == "originalhardwarereference" and not negatives:
                key = json.dumps([kind, row.get("hardware_reference", hardware_key)], sort_keys=True)
            elif channel.casefold() in shared:
                key = json.dumps([kind, negatives])
            elif (kind in {"mean", "specifiedpair"} and len(set(negatives)) == len(negatives)
                  and len(negatives) >= 2 and all(negatives)
                  and (kind != "specifiedpair" or len(negatives) == 2)):
                key = json.dumps([kind, negatives])
            else:
                continue
        else:
            role, suffix = canonical_electrode_role(channel)
            key = f"label-only:{suffix}:reference-unverified"
        if role:
            group = groups.setdefault(key, {})
            if role in group and group[role] != channel:
                duplicate_roles.setdefault(key, set()).add(role)
            else:
                group[role] = channel

    # First search every group for a physical solution, then consider virtual Oz.
    conflicting_required: set[str] = set()
    for virtual in (False, True):
        for key, group in groups.items():
            dups = duplicate_roles.get(key, set())
            needed_roles = set(requested)
            if virtual and "Oz" in needed_roles and "Oz" not in group and {"O1", "O2"} <= group.keys():
                needed_roles = (needed_roles - {"Oz"}) | {"O1", "O2"}
            if dups & needed_roles:
                conflicting_required.update(dups & needed_roles)
                continue
            derived = None
            resolved = dict(group)
            if virtual and "Oz" in requested and "Oz" not in resolved and {"O1", "O2"} <= group.keys():
                derived = VirtualOz(group["O1"], group["O2"])
                resolved["Oz"] = derived.name
            if not all(role in resolved for role in requested):
                continue
            channels = tuple(resolved[role] for role in requested)
            sources = tuple(dict.fromkeys(
                source for channel in channels
                for source in ((derived.o1, derived.o2) if derived and channel == derived.name else (channel,))
            ))
            return ElectrodeRolePlan(requested, channels, sources, key,
                                     "formula_verified" if formula_rows else "label_only", derived)
    if conflicting_required:
        raise ValueError(
            f"ELECTRODE_ROLE_DUPLICATE: 必需电极角色存在重复映射（{', '.join(sorted(conflicting_required))}）"
        )
    raise ValueError(f"ELECTRODE_ROLES_UNAVAILABLE: no verified same-reference group for {requested}")
