"""Resolve the reference scheme for a selected microstates signal view."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
import hashlib
import json

from app.scientific.electrodes.common_reference import common_channel_sites, registered_spatial_sites
from app.scientific.primitives import MicrostatesUnavailableError


def microstates_reference_identity(montage_id: str | None, catalogue: Iterable[dict], labels) -> str:
    payload = {
        "montage_id": montage_id or "",
        "labels": labels or (),
        "catalogue": [
            {
                "id": entry.get("id"),
                "fingerprint": entry.get("fingerprint"),
                "average_reference_labels": entry.get("average_reference_labels") or (),
                "is_acquisition_default": entry.get("is_acquisition_default") is True,
            }
            for entry in catalogue if isinstance(entry, dict)
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def microstates_reference_profile_id(
    catalogue: Iterable[dict],
    reference_labels: Sequence[str] | None,
    selected_montage_id: str | None,
) -> str | None:
    if not reference_labels:
        return None
    expected = tuple(sorted(label.casefold() for label in reference_labels))
    matching = [
        entry for entry in catalogue
        if isinstance(entry, dict)
        and tuple(sorted(
            str(label).strip().casefold()
            for label in entry.get("average_reference_labels", ())
            if str(label).strip()
        )) == expected
    ]
    selected = next((entry for entry in matching if str(entry.get("id", "")) == selected_montage_id), None)
    default = next((entry for entry in matching if entry.get("is_acquisition_default") is True), None)
    source = selected or default
    if source is None:
        source_ids = {
            str(entry.get("source_profile_id") or entry.get("id") or "")
            for entry in matching
            if str(entry.get("source_profile_id") or entry.get("id") or "")
        }
        if len(source_ids) != 1:
            return None
        return next(iter(source_ids))
    return str(source.get("source_profile_id") or source.get("id") or "") or None


def _normalize_labels(labels: Iterable[str]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in labels:
        label = str(value).strip()
        key = label.casefold()
        if label and key not in seen:
            seen.add(key)
            result.append(label)
    return tuple(result)


def _verified_mean_reference_labels(source: dict | None) -> tuple[str, ...]:
    """Return labels only when the saved formulas actually apply their mean."""
    if not isinstance(source, dict):
        return ()
    raw_declared = tuple(source.get("average_reference_labels") or ())
    declared = _normalize_labels(raw_declared)
    if len(declared) != len(raw_declared):
        raise MicrostatesUnavailableError(
            "INVALID_CONFIGURED_AVERAGE_REFERENCE",
            "通道配置中的微状态平均参考组包含重复或空通道标签。",
        )
    formulas = source.get("formulas")
    if not declared or not isinstance(formulas, (list, tuple)) or not formulas:
        return ()
    expected = tuple(sorted(label.casefold() for label in declared))
    for formula in formulas:
        if not isinstance(formula, dict) or str(formula.get("negative_kind", "")).strip().casefold() != "mean":
            return ()
        raw_labels = tuple(formula.get("negative_labels") or ())
        labels = _normalize_labels(raw_labels)
        if len(labels) != len(raw_labels):
            raise MicrostatesUnavailableError(
                "INVALID_CONFIGURED_AVERAGE_REFERENCE",
                "通道配置中的微状态平均参考组包含重复或空通道标签。",
            )
        if tuple(sorted(label.casefold() for label in labels)) != expected:
            return ()
    return declared


def resolve_configured_microstates_reference(
    provenance: dict,
    montage_catalogue: Iterable[dict] = (),
    available_channels: Iterable[str] | None = None,
    excluded_bad_channels: Iterable[str] = (),
    *,
    montage_id: str | None = None,
) -> tuple[str, ...] | None:
    """Resolve the saved channel-configuration average group.

    The group is metadata from the verified recording snapshot.  It is kept
    separate from the currently selected WPF display montage.
    """
    entries = [entry for entry in montage_catalogue if isinstance(entry, dict)]
    selected: dict | None = None
    if montage_id:
        matches = [entry for entry in entries if str(entry.get("id", "")) == montage_id]
        if len(matches) > 1:
            raise MicrostatesUnavailableError(
                "AMBIGUOUS_CONFIGURED_AVERAGE_REFERENCE",
                "所选通道配置存在重复身份，无法确定微状态平均参考组。",
            )
        selected = matches[0] if matches else None
    else:
        defaults = [entry for entry in entries if entry.get("is_acquisition_default") is True]
        if len(defaults) > 1:
            raise MicrostatesUnavailableError(
                "AMBIGUOUS_CONFIGURED_AVERAGE_REFERENCE",
                "录音包含多个默认通道配置，无法确定微状态平均参考组。",
            )
        selected = defaults[0] if defaults else None
        if selected is None and len(entries) == 1:
            selected = entries[0]

    default_entries = [entry for entry in entries if entry.get("is_acquisition_default") is True]
    if len(default_entries) > 1:
        raise MicrostatesUnavailableError(
            "AMBIGUOUS_CONFIGURED_AVERAGE_REFERENCE",
            "录音包含多个默认通道配置，无法确定微状态平均参考组。",
        )

    # Prefer the profile actually selected for this analysis when it defines
    # an average group. Otherwise use the immutable acquisition default; if
    # that has no group, an unambiguous configured group elsewhere in the
    # recording's verified catalogue is still the recording's configured CAR.
    selected_labels = _verified_mean_reference_labels(selected)
    if not selected_labels and montage_id and str(provenance.get("montage_id", "")) == montage_id:
        selected_labels = _verified_mean_reference_labels(provenance)

    default_labels = _verified_mean_reference_labels(default_entries[0]) if default_entries else ()
    configured_groups: dict[tuple[str, ...], tuple[str, ...]] = {}
    for entry in entries:
        labels = _verified_mean_reference_labels(entry)
        if labels:
            configured_groups.setdefault(tuple(sorted(label.casefold() for label in labels)), labels)

    if selected_labels:
        raw_configured = selected_labels
    elif default_labels:
        raw_configured = default_labels
    elif len(configured_groups) == 1:
        raw_configured = next(iter(configured_groups.values()))
    elif len(configured_groups) > 1:
        raise MicrostatesUnavailableError(
            "AMBIGUOUS_CONFIGURED_AVERAGE_REFERENCE",
            "录音存在多个不同的平均参考组，无法唯一确定微状态参考。",
        )
    else:
        source = selected or (provenance if not entries else {})
        raw_configured = _verified_mean_reference_labels(source)
    configured = _normalize_labels(raw_configured)
    if len(configured) != len(raw_configured):
        raise MicrostatesUnavailableError(
            "INVALID_CONFIGURED_AVERAGE_REFERENCE",
            "通道配置中的微状态平均参考组包含重复或空通道标签。",
        )
    # Older recordings may not have a catalogue. Their immutable acquisition
    # provenance is the only available source of the configured reference.
    if not configured:
        return None

    if available_channels is None:
        return configured
    available = {str(label).strip().casefold() for label in available_channels if str(label).strip()}
    bad = {str(label).strip().casefold() for label in excluded_bad_channels if str(label).strip()}
    usable = tuple(label for label in configured if label.casefold() in available and label.casefold() not in bad)
    if len(usable) < 2 or len(usable) != len(configured):
        raise MicrostatesUnavailableError(
            "INVALID_CONFIGURED_AVERAGE_REFERENCE",
            "通道配置中的微状态平均参考组缺少可用物理 EEG 通道，无法计算。",
        )
    return usable


def resolve_microstates_reference(
    formulas: Sequence[dict | None],
    excluded_bad_channels: Iterable[str] = (),
) -> tuple[bool, tuple[str, ...], str]:
    """Return whether algorithm CAR is needed, reference labels, and provenance source."""
    bad = {str(label).strip().casefold() for label in excluded_bad_channels}
    mean_groups = [
        tuple(
            str(label).strip()
            for label in (formula.get("negative_labels") or ())
            if str(label).strip() and str(label).strip().casefold() not in bad
        )
        for formula in formulas
        if formula is not None and str(formula.get("negative_kind", "")).strip().casefold() == "mean"
    ]
    if not mean_groups:
        return True, (), "microstates_algorithm_fallback"

    normalized_groups = [tuple(sorted(label.casefold() for label in group)) for group in mean_groups]
    if len(mean_groups) != len(formulas) or len(set(normalized_groups)) != 1 or len(mean_groups[0]) < 2:
        raise MicrostatesUnavailableError(
            "INCONSISTENT_REFERENCE_SCHEME",
            "所选微状态导联混用了不同参考方式，无法在不改变信号含义的情况下计算。",
        )

    return False, mean_groups[0], "recording_montage_snapshot"


def microstate_sites(provenance: dict, outputs: Sequence[str]) -> dict[str, str]:
    rows = provenance.get("formulas")
    if not rows and provenance.get("signal_mode") != "acquisition_montage":
        return {}
    sites = registered_spatial_sites(rows, outputs, allow_pair=True)
    if not sites:
        raise MicrostatesUnavailableError(
            "MICROSTATES_REQUIRES_COMMON_REFERENCE",
            "微状态需要完整的共同参考、唯一的物理正端及一致的参考权重。",
        )
    return sites


def resolve_selected_microstates_reference(
    formulas: Sequence[dict | None],
) -> tuple[bool, tuple[str, ...], str, str]:
    """Validate the reference semantics of the selected montage.

    A selected montage is already the signal consumed by preprocessing.  The
    microstates service must therefore never apply a second CAR.  We only
    accept a montage whose outputs share one reference scheme; arbitrary
    bipolar/mixed formulas would not describe one common-reference topography.
    """
    if not formulas:
        raise MicrostatesUnavailableError(
            "MICROSTATES_REFERENCE_UNAVAILABLE",
            "所选导联没有可验证的参考公式，无法保证微状态拓扑的参考一致性。",
        )

    normalized = []
    for formula in formulas:
        if not isinstance(formula, dict):
            raise MicrostatesUnavailableError(
                "INVALID_SELECTED_MONTAGE_REFERENCE",
                "所选导联包含无效的参考公式。",
            )
        kind = str(formula.get("negative_kind", "")).strip().casefold()
        labels = _normalize_labels(formula.get("negative_labels") or ())
        raw_labels = tuple(formula.get("negative_labels") or ())
        if len(labels) != len(raw_labels):
            raise MicrostatesUnavailableError(
                "INVALID_SELECTED_MONTAGE_REFERENCE",
                "所选导联包含重复或空的参考通道。",
            )
        normalized.append((kind, tuple(sorted(label.casefold() for label in labels)), labels))

    kinds = {kind for kind, _, _ in normalized}
    groups = {group for _, group, _ in normalized}
    if len(kinds) != 1 or len(groups) != 1:
        raise MicrostatesUnavailableError(
            "MICROSTATES_REQUIRES_COMMON_REFERENCE",
            "微状态需要所有输出导联使用同一参考；当前导联包含混合或双极参考。",
        )

    kind = next(iter(kinds))
    labels = normalized[0][2]
    if kind == "originalhardwarereference":
        if labels:
            raise MicrostatesUnavailableError(
                "INVALID_SELECTED_MONTAGE_REFERENCE",
                "原始硬件参考导联不应声明负参考通道。",
            )
        mode = "original_hardware_reference"
    elif kind == "mean":
        if len(labels) < 2:
            raise MicrostatesUnavailableError(
                "INVALID_SELECTED_MONTAGE_REFERENCE",
                "平均参考至少需要两个有效参考通道。",
            )
        mode = "mean_reference"
    elif kind == "specifiedpair":
        if len(labels) != 2:
            raise MicrostatesUnavailableError(
                "INVALID_SELECTED_MONTAGE_REFERENCE",
                "指定双参考必须包含两个参考通道。",
            )
        mode = "specified_pair_reference"
    elif kind == "channel":
        if not common_channel_sites(formulas):
            raise MicrostatesUnavailableError(
                "INVALID_SELECTED_MONTAGE_REFERENCE",
                "通道参考需要可验证的共同负端及不同的物理正端。",
            )
        mode = "channel_reference"
    else:
        raise MicrostatesUnavailableError(
            "MICROSTATES_REQUIRES_COMMON_REFERENCE",
            "当前导联参考方式不支持微状态拓扑计算。",
        )

    return False, labels, "selected_montage_snapshot", mode
