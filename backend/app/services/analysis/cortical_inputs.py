"""Ordered EEG channel eligibility and spatial evidence for analysis services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

from app.scientific.electrodes.common_reference import common_channel_sites
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.services.analysis.montage_formula_validation import (
    index_montage_formulas, is_single_electrode_formula,
)


@dataclass(frozen=True)
class CorticalSelection:
    indices: list[int]
    channels: list[str]
    labels: dict[str, str]
    excluded: list[str]


def select_cortical_channels(
    channel_names: Sequence[str], scientific: set[str], provenance: dict,
    excluded_roles: Iterable[str], *, require_single: bool,
    check_cancelled: Callable[[], None],
) -> CorticalSelection:
    """Keep prepared column order. Derived leads may have spectra but no scalp site."""
    shared = common_channel_sites(provenance.get("formulas"))
    indexed, duplicates = index_montage_formulas(provenance)
    has_formulas = bool(provenance.get("formulas"))
    excluded = list(excluded_roles)
    seen = {name.casefold() for name in excluded}
    indices, channels, labels = [], [], {}
    for idx, name in enumerate(channel_names):
        check_cancelled()
        key = name.casefold()
        cortical = key in scientific and canonical_channel_key(shared.get(key, name)) not in NON_CORTICAL_CHANNEL_KEYS
        formula = indexed.get(key)
        single = not has_formulas or key in shared or (
            key not in duplicates and formula is not None and is_single_electrode_formula(name, formula)
        )
        if not cortical or (require_single and not single):
            if key not in seen:
                excluded.append(name)
                seen.add(key)
            continue
        indices.append(idx)
        channels.append(name)
        if single:
            labels[name] = str(formula["positive"]).strip() if formula else name
    return CorticalSelection(indices, channels, labels, excluded)


def spatial_cache_inputs(provenance: dict, channel_names: Sequence[str], scientific: set[str]) -> dict:
    """Bind output order, reference and projection even for sources without a geometry digest."""
    return {
        "order": list(channel_names),
        "scientific": sorted(scientific),
        **{key: provenance.get(key) for key in (
            "snapshot_sha256", "montage_name", "analysis_reference",
            "formulas", "map_positions", "electrode_geometry",
        )},
    }
