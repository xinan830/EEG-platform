"""Role-based channel discovery, ranking, and modality provenance for sleep staging."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from app.models.sleep_staging import SleepModalityMode, SleepStagingChannelCandidate
from app.scientific.primitives.connectivity import canonical_channel_key
from app.scientific.primitives.sleep_staging import SleepStagingUnavailableError
from app.services.recordings.physiological_channel_identity import ResolvedChannelRole

PREFERRED_EEG_KEYS = ("C4", "C3", "F4", "F3", "CZ", "O2", "O1")


@dataclass(frozen=True)
class ResolvedSleepChannelSelection:
    eeg_candidates: tuple[SleepStagingChannelCandidate, ...]
    eog_candidates: tuple[SleepStagingChannelCandidate, ...]
    emg_candidates: tuple[SleepStagingChannelCandidate, ...]
    eeg_channel: SleepStagingChannelCandidate | None
    eog_channel: SleepStagingChannelCandidate | None
    emg_channel: SleepStagingChannelCandidate | None


def preferred_eeg_rank(label: str) -> tuple[int, str]:
    key = canonical_channel_key(label)
    if key in PREFERRED_EEG_KEYS:
        return (PREFERRED_EEG_KEYS.index(key), label.casefold())
    return (len(PREFERRED_EEG_KEYS), label.casefold())


def compute_modality_mode(
    eog: SleepStagingChannelCandidate | None,
    emg: SleepStagingChannelCandidate | None,
) -> SleepModalityMode:
    if eog is not None and emg is not None:
        return "eeg_eog_proxy_emg" if eog.is_eog_proxy else "eeg_eog_emg"
    if eog is not None:
        return "eeg_eog_proxy" if eog.is_eog_proxy else "eeg_eog"
    if emg is not None:
        return "eeg_emg"
    return "eeg_only"


def build_modality_warnings(
    eog: SleepStagingChannelCandidate | None,
    emg: SleepStagingChannelCandidate | None,
    roles: Sequence[ResolvedChannelRole],
) -> list[str]:
    warnings: list[str] = []
    if emg is None:
        has_non_chin_emg = any(
            r.identity.primary_type == "emg" and r.identity.site != "chin" for r in roles
        )
        if has_non_chin_emg:
            warnings.append("未配置下颌 EMG（已排除非下颌/腿部 EMG），REM 与 N1/清醒期边界置信度可能偏低。")
        else:
            warnings.append("当前未接入下颌 EMG，系统以下颌缺省模式运行；REM 与 N1/清醒期边界置信度可能偏低。")
    if eog is not None and eog.is_eog_proxy:
        warnings.append(f"当前使用脑电通道 {eog.name} 兼任 EOG 眼电代理（非独立眼电贴片）。")
    if eog is None:
        warnings.append("当前未配置 EOG 眼电或 EOG 代理通道，系统按无眼电模式运行。")
    return warnings


def _to_candidate(role: ResolvedChannelRole, *, name: str | None = None, is_eog_proxy: bool | None = None) -> SleepStagingChannelCandidate:
    return SleepStagingChannelCandidate(
        name=name or role.name,
        primary_type=role.identity.primary_type,
        site=role.identity.site,
        is_eog_proxy=role.identity.is_eog_proxy if is_eog_proxy is None else is_eog_proxy,
        source_key=role.source_key,
        identity_source=role.identity_source,
    )


def _pick_eeg(
    candidates: Sequence[SleepStagingChannelCandidate],
    explicit_eeg: str | None,
) -> SleepStagingChannelCandidate | None:
    if explicit_eeg is not None:
        target_key = explicit_eeg.strip().casefold()
        for item in candidates:
            if item.name.casefold() == target_key:
                return item
        raise SleepStagingUnavailableError("SLEEP_STAGING_CHANNEL_INVALID", f"所选 EEG 通道不可用或未确认：{explicit_eeg}")
    if not candidates:
        return None
    return min(candidates, key=lambda item: preferred_eeg_rank(item.name))


def _pick_eog(
    candidates: Sequence[SleepStagingChannelCandidate],
    explicit_eog: str | None,
    chosen_eeg: SleepStagingChannelCandidate | None,
) -> SleepStagingChannelCandidate | None:
    eeg_source = chosen_eeg.source_key if chosen_eeg is not None else None
    if explicit_eog is not None:
        key = explicit_eog.strip()
        if key.casefold() == "none":
            return None
        for item in candidates:
            if item.source_key.casefold() == key.casefold() or item.name.casefold() == key.casefold():
                if eeg_source and item.source_key == eeg_source:
                    raise SleepStagingUnavailableError(
                        "SLEEP_STAGING_CHANNEL_INVALID",
                        f"EOG 代理通道 {item.name} 与主 EEG 使用同一物理电极，不能重复作为眼电输入。",
                    )
                return item
        raise SleepStagingUnavailableError("SLEEP_STAGING_CHANNEL_INVALID", f"所选 EOG 通道不可用：{explicit_eog}")
    for item in candidates:
        if not eeg_source or item.source_key != eeg_source:
            return item
    return None


def _pick_emg(
    candidates: Sequence[SleepStagingChannelCandidate],
    explicit_emg: str | None,
) -> SleepStagingChannelCandidate | None:
    if explicit_emg is not None:
        key = explicit_emg.strip()
        if key.casefold() == "none":
            return None
        for item in candidates:
            if item.source_key.casefold() == key.casefold() or item.name.casefold() == key.casefold():
                return item
        raise SleepStagingUnavailableError("SLEEP_STAGING_CHANNEL_INVALID", f"所选下颌 EMG 通道不可用：{explicit_emg}")
    return candidates[0] if candidates else None


def resolve_sleep_channel_selection(
    roles: Sequence[ResolvedChannelRole],
    channel_pool: Sequence[str],
    formulas: Sequence[dict],
    *,
    explicit_eeg: str | None,
    explicit_eog: str | None,
    explicit_emg: str | None,
) -> ResolvedSleepChannelSelection:
    role_by_name = {role.name.casefold(): role for role in roles}
    formula_by_name = {
        str(f.get("name", "")).strip().casefold(): f
        for f in formulas
        if isinstance(f, dict) and f.get("name")
    }

    eeg_candidates: list[SleepStagingChannelCandidate] = []
    for ch_name in channel_pool:
        formula = formula_by_name.get(ch_name.casefold())
        positive_name = str(formula.get("positive", "")).strip() if formula else ch_name
        matched = role_by_name.get(positive_name.casefold()) or role_by_name.get(ch_name.casefold())
        if matched is None or not matched.identity.is_eeg_primary:
            continue
        eeg_candidates.append(_to_candidate(matched, name=ch_name))

    eog_dedicated = [_to_candidate(r, is_eog_proxy=False) for r in roles if r.identity.primary_type == "dedicated_eog"]
    eog_proxies = [_to_candidate(r, is_eog_proxy=True) for r in roles if r.identity.is_eog_proxy]
    eog_candidates = eog_dedicated + eog_proxies
    emg_candidates = [
        _to_candidate(r, is_eog_proxy=False)
        for r in roles
        if r.identity.primary_type == "emg" and r.identity.site == "chin"
    ]

    chosen_eeg = _pick_eeg(eeg_candidates, explicit_eeg)
    chosen_eog = _pick_eog(eog_candidates, explicit_eog, chosen_eeg)
    chosen_emg = _pick_emg(emg_candidates, explicit_emg)
    return ResolvedSleepChannelSelection(
        eeg_candidates=tuple(eeg_candidates),
        eog_candidates=tuple(eog_candidates),
        emg_candidates=tuple(emg_candidates),
        eeg_channel=chosen_eeg,
        eog_channel=chosen_eog,
        emg_channel=chosen_emg,
    )
