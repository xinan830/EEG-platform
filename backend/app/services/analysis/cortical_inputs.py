"""Ordered EEG channel eligibility and spatial evidence for analysis services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

from app.scientific.contracts.signal_input_identity import parse_signal_label
from app.scientific.electrodes.common_reference import common_channel_sites
from app.scientific.primitives import NON_CORTICAL_CHANNEL_KEYS, canonical_channel_key
from app.services.recordings.recording_channel_roles import resolve_recording_roles, role_fingerprint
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
        single = (
            (parse_signal_label(name).structure != "bipolar")
            if not has_formulas
            else key in shared or (
                key not in duplicates and formula is not None and is_single_electrode_formula(name, formula)
            )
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
            "snapshot_sha256", "analysis_reference",
            "formulas", "map_positions", "electrode_geometry",
        )},
    }


def analysis_montage(recordings, recording_id, montage_id):
    recording = recordings.require_recording(recording_id)
    return recordings.select_analysis_montage(recording, montage_id) if montage_id else recording


def require_cortical_names(names, error_type) -> set[str]:
    scientific = {name.casefold() for name in names}
    if not any(canonical_channel_key(name) not in NON_CORTICAL_CHANNEL_KEYS for name in scientific):
        raise error_type("INSUFFICIENT_CORTICAL_CHANNELS", "未检测到已确认的皮层 EEG 通道。")
    return scientific


def cortical_roles(recordings, target):
    storage_dir = getattr(recordings, "storage_dir", None)
    if storage_dir is None or not hasattr(target, "extension"):
        return ()
    return resolve_recording_roles(storage_dir, target)


def input_identity(recordings, target, prepared):
    roles = cortical_roles(recordings, target)
    signature = str(role_fingerprint(recordings.storage_dir, target) or "") if roles else ""
    source = getattr(getattr(prepared, "contract", None), "identity", None)
    return roles, signature, str(source or getattr(prepared, "source_identity", "") or "")


def attach_request_id(response, request_id):
    """Refresh only the request metadata present on the detached DTO."""
    if "request_id" in response.provenance:
        response.provenance["request_id"] = request_id
    evidence = response.provenance.get("effective_evidence")
    if isinstance(evidence, dict):
        evidence["request_id"] = request_id
    return response
