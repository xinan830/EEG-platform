"""Posterior ROI resolution and Scheme A time-domain virtual Oz synthesis."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from .common_reference import common_channel_sites

_SUPPORTED_ROLES = {
    "pz": "Pz", "oz": "Oz", "o1": "O1", "o2": "O2", "fz": "Fz", "f3": "F3", "f4": "F4",
}
_SUFFIXES = ("", "-ref", "-avg")


def canonical_electrode_role(label: str) -> tuple[str | None, str]:
    """Return canonical single-electrode role and reference suffix, or (None, '') for bipolar/other."""
    text = str(label).strip()
    if not text:
        return None, ""
    lowered = text.casefold()
    for suffix in ("-ref", "-avg"):
        if lowered.endswith(suffix):
            base = lowered[: -len(suffix)]
            role = _SUPPORTED_ROLES.get(base)
            return (role, suffix) if role is not None else (None, "")
    role = _SUPPORTED_ROLES.get(lowered)
    return (role, "") if role is not None else (None, "")


def formula_role_matcher(formulas: Sequence[dict[str, Any]]):
    """Match a physical role against the full recording snapshot."""
    shared = common_channel_sites(formulas)
    by_name = {
        str(row.get("name", "")).strip().casefold(): row
        for row in formulas
        if isinstance(row, dict) and row.get("name")
    }

    def matches(channel: str, role: str) -> bool:
        entry = by_name.get(str(channel).strip().casefold())
        if entry is None or len(by_name) != len(formulas):
            return False
        positive = str(entry.get("positive", "")).strip()
        kind = str(entry.get("negative_kind", "")).strip().casefold()
        negatives = tuple(entry.get("negative_labels") or ())
        if positive.casefold() != role.casefold():
            return False
        key = channel.strip().casefold()
        if key in shared:
            return True
        base = positive.casefold()
        if kind == "originalhardwarereference" and not negatives:
            return key in (base, base + "-ref")
        return kind == "mean" and len(negatives) >= 2 and key in (base, base + "-avg")

    return matches


def formula_reference_matcher(formulas: Sequence[dict[str, Any]]):
    """Return a strict same-reference check, or None when formulas are unavailable."""
    shared = common_channel_sites(formulas)
    by_name = {
        str(row.get("name", "")).strip().casefold(): row
        for row in formulas
        if isinstance(row, dict) and row.get("name")
    }
    if not by_name:
        return None

    def reference_key(channel: str) -> tuple[str, tuple[str, ...]] | None:
        entry = by_name.get(str(channel).strip().casefold())
        if entry is None:
            return None
        kind = str(entry.get("negative_kind", "")).strip().casefold()
        negatives = tuple(sorted(str(label).strip().casefold() for label in entry.get("negative_labels") or ()))
        if channel.strip().casefold() in shared:
            return kind, negatives
        if kind == "originalhardwarereference" and not negatives:
            return kind, ()
        if kind == "mean" and len(negatives) >= 2:
            return kind, negatives
        return None

    def matches(channels: Sequence[str]) -> bool:
        keys = [reference_key(channel) for channel in channels]
        return bool(keys) and all(key is not None and key == keys[0] for key in keys)

    return matches


@dataclass(frozen=True)
class PosteriorRoiPlan:
    mode: str
    source_channels: tuple[str, ...]
    roi_channels: tuple[str, ...]
    virtual_oz_sources: tuple[str, str] | None
    label: str

    def to_evidence(self) -> dict[str, Any]:
        return {
            "roi_mode": self.mode,
            "roi_channels": list(self.roi_channels),
            "source_channels": list(self.source_channels),
            "virtual_oz_sources": list(self.virtual_oz_sources) if self.virtual_oz_sources else None,
            "roi_label": self.label,
            "virtual_oz_method": "time_domain_mean_0.5*(O1+O2)" if self.virtual_oz_sources else None,
            "psd_aggregation": "linear_psd_mean" if len(self.roi_channels) > 1 else "single_channel",
        }


def resolve_posterior_roi(
    available_channels: Sequence[str],
    *,
    preferred_channel: str | None = None,
    allow_single_channel_fallback: bool = True,
    role_matcher: Callable[[str, str], bool] | None = None,
    reference_matcher: Callable[[Sequence[str]], bool] | None = None,
) -> PosteriorRoiPlan:
    """Resolve posterior ROI channels (Pz+Oz, or Pz+virtual_Oz((O1+O2)/2) when Oz is absent)."""
    preserved: list[str] = []
    seen_folded: set[str] = set()
    by_folded: dict[str, str] = {}
    for ch in available_channels:
        name = str(ch)
        folded = name.casefold()
        if folded not in seen_folded:
            seen_folded.add(folded)
            preserved.append(name)
            by_folded[folded] = name

    by_suffix: dict[str, dict[str, str]] = {suffix: {} for suffix in _SUFFIXES}
    for name in preserved:
        role, suffix = canonical_electrode_role(name)
        if role is None and role_matcher is not None:
            role = next((r for r in ("Pz", "Oz", "O1", "O2") if role_matcher(name, r)), None)
        if role in {"Pz", "Oz", "O1", "O2"} and role not in by_suffix[suffix]:
            if role_matcher is not None and not role_matcher(name, role):
                continue
            by_suffix[suffix][role] = name

    suffix_order: list[str] = []
    if preferred_channel:
        _, pref_suffix = canonical_electrode_role(preferred_channel)
        if pref_suffix in _SUFFIXES:
            suffix_order.append(pref_suffix)
    for suffix in _SUFFIXES:
        if "Pz" in by_suffix[suffix] and suffix not in suffix_order:
            suffix_order.append(suffix)
    for suffix in _SUFFIXES:
        if suffix not in suffix_order:
            suffix_order.append(suffix)

    def _pick(groups: list[dict[str, str]]) -> PosteriorRoiPlan | None:
        def compatible(*channels: str) -> bool:
            return reference_matcher is None or reference_matcher(channels)

        for roles in groups:
            pz, oz, o1, o2 = roles.get("Pz"), roles.get("Oz"), roles.get("O1"), roles.get("O2")
            if pz and oz and compatible(pz, oz):
                return PosteriorRoiPlan(
                    mode="posterior_roi_pz_oz",
                    source_channels=(pz, oz),
                    roi_channels=(pz, oz),
                    virtual_oz_sources=None,
                    label=f"{pz} + {oz}",
                )
            if pz and o1 and o2 and compatible(pz, o1, o2):
                return PosteriorRoiPlan(
                    mode="posterior_roi_pz_virtual_oz",
                    source_channels=(pz, o1, o2),
                    roi_channels=(pz, f"virtual_Oz({o1}+{o2})"),
                    virtual_oz_sources=(o1, o2),
                    label=f"{pz} + 虚拟Oz(({o1}+{o2})/2)",
                )
        for roles in groups:
            oz, o1, o2, pz = roles.get("Oz"), roles.get("O1"), roles.get("O2"), roles.get("Pz")
            if oz:
                return PosteriorRoiPlan(
                    mode="posterior_roi_oz_only",
                    source_channels=(oz,),
                    roi_channels=(oz,),
                    virtual_oz_sources=None,
                    label=oz,
                )
            if o1 and o2 and compatible(o1, o2):
                return PosteriorRoiPlan(
                    mode="posterior_roi_virtual_oz_only",
                    source_channels=(o1, o2),
                    roi_channels=(f"virtual_Oz({o1}+{o2})",),
                    virtual_oz_sources=(o1, o2),
                    label=f"虚拟Oz(({o1}+{o2})/2)",
                )
            if pz:
                return PosteriorRoiPlan(
                    mode="posterior_roi_pz_only",
                    source_channels=(pz,),
                    roi_channels=(pz,),
                    virtual_oz_sources=None,
                    label=f"{pz}（单用 Pz）",
                )
        return None

    ordered_groups = [by_suffix[s] for s in suffix_order if by_suffix[s]]
    if (plan := _pick(ordered_groups)) is not None:
        return plan

    if allow_single_channel_fallback and preferred_channel:
        matched = by_folded.get(str(preferred_channel).strip().casefold())
        if matched is not None:
            fallback_role = matched.partition("-")[0]  # candidate only; matcher verifies the complete formula
            if role_matcher is not None and not role_matcher(matched, fallback_role):
                raise ValueError(f"单通道回退来源未通过电极与参考公式校验：{matched}")
            return PosteriorRoiPlan(
                mode="single_channel",
                source_channels=(matched,),
                roi_channels=(matched,),
                virtual_oz_sources=None,
                label=matched,
            )
    raise ValueError(f"无法解析后枕 ROI 通道（可用通道：{preserved}）")


def synthesize_posterior_roi_signals(
    window_v: np.ndarray,
    channel_names: Sequence[str],
    plan: PosteriorRoiPlan,
) -> np.ndarray:
    """Synthesize (n_samples, n_roi_channels) float64 V array; Oz_virtual(t) = 0.5*(O1(t)+O2(t))."""
    data = np.asarray(window_v, dtype=np.float64)
    index_by_folded = {str(name).casefold(): idx for idx, name in enumerate(channel_names)}
    if plan.virtual_oz_sources is None:
        indices = [index_by_folded[ch.casefold()] for ch in plan.source_channels]
        return np.ascontiguousarray(data[:, indices], dtype=np.float64)

    o1_name, o2_name = plan.virtual_oz_sources
    o1_idx = index_by_folded[o1_name.casefold()]
    o2_idx = index_by_folded[o2_name.casefold()]
    oz_virtual = 0.5 * (data[:, o1_idx] + data[:, o2_idx])
    pz_candidates = [ch for ch in plan.source_channels if ch.casefold() not in {o1_name.casefold(), o2_name.casefold()}]
    if pz_candidates:
        pz_idx = index_by_folded[pz_candidates[0].casefold()]
        return np.ascontiguousarray(np.column_stack((data[:, pz_idx], oz_virtual)), dtype=np.float64)
    return np.ascontiguousarray(oz_virtual[:, None], dtype=np.float64)


def slice_block_channels(
    values_v: np.ndarray,
    channel_names: Sequence[str],
    target_channels: Sequence[str],
) -> tuple[np.ndarray, tuple[str, ...]]:
    """Slice only the required channel columns from a multi-channel sample block."""
    index_by_folded = {str(name).casefold(): idx for idx, name in enumerate(channel_names)}
    indices = [index_by_folded[str(ch).casefold()] for ch in target_channels]
    selected_names = tuple(str(channel_names[idx]) for idx in indices)
    return np.ascontiguousarray(values_v[:, indices], dtype=np.float64), selected_names
