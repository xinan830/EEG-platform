"""Shared montage formula & group common-reference validation for EEG analyses."""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from app.scientific.electrodes.common_reference import registered_spatial_sites
from app.scientific.primitives import (
    MIN_CORTICAL_CHANNELS,
    STANDARD_19_EEG_CHANNELS,
    NON_CORTICAL_CHANNEL_KEYS,
    SourceLocalizationUnavailableError,
    canonical_channel_key,
    canonicalize_template_sensor_name,
)
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
    scientific_channel_names,
)


def is_single_electrode_formula(channel: str, formula: Mapping[str, object]) -> bool:
    """Return True if a montage output formula derives from a single positive electrode."""
    kind = str(formula.get("negative_kind", "")).casefold()
    negatives = formula.get("negative_labels") or ()
    positive = str(formula.get("positive", "")).strip()
    return bool(
        positive
        and canonical_channel_key(positive) == canonical_channel_key(channel)
        and (
            (kind == "originalhardwarereference" and not negatives)
            or (kind == "mean" and len(negatives) >= 2)
        )
    )


def _reference_signature(
    channel_name: str,
    formula: Mapping[str, object],
) -> tuple[str, tuple[str, str, tuple[str, ...], tuple[float, ...]]]:
    positive_raw = str(formula.get("positive", "")).strip()
    if not positive_raw:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_REFERENCE_INVALID",
            f"通道 {channel_name} 缺少物理正端电极定义。",
        )
    positive_key = canonical_channel_key(positive_raw)
    channel_ref = str(formula.get("negative_kind", "")).casefold() == "channel"
    if positive_key != canonical_channel_key(channel_name) and not channel_ref:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_REFERENCE_INVALID",
            f"通道 {channel_name} 的正端电极（{positive_raw}）与输出通道名不一致。",
        )
    kind = str(formula.get("negative_kind", "")).strip().casefold()
    labels = tuple(canonical_channel_key(str(item)) for item in (formula.get("negative_labels") or ()))
    raw_weights = tuple(float(w) for w in (formula.get("negative_weights") or ()))
    if any(not label for label in labels) or len(set(labels)) != len(labels):
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_REFERENCE_INVALID", "参考电极必须唯一且非空。"
        )
    if raw_weights and (len(raw_weights) != len(labels)
                        or any(not math.isfinite(w) for w in raw_weights)):
        raise SourceLocalizationUnavailableError("SOURCE_LOCALIZATION_REFERENCE_INVALID", "参考权重无效。")
    pairs = sorted(zip(labels, raw_weights or (1.0 / len(labels),) * len(labels))) if labels else []
    negatives = tuple(label for label, _ in pairs)
    weights = tuple(weight for _, weight in pairs)

    if kind == "originalhardwarereference" and not negatives:
        return positive_key, (kind, "", (), ())
    if kind == "mean" and len(negatives) >= 2:
        return positive_key, (kind, "", negatives, weights)
    if (kind == "channel" and len(negatives) == 1 and negatives[0] and negatives[0] != positive_key
            and weights == (1.0,) and channel_name.upper() in {positive_key, f"{positive_key}-{negatives[0]}"}):
        return positive_key, (kind, negatives[0], negatives, weights)
    raise SourceLocalizationUnavailableError(
        "SOURCE_LOCALIZATION_REFERENCE_INVALID",
        f"通道 {channel_name} 使用了不受支持的参考公式（negative_kind={kind!r}）。",
    )


def index_montage_formulas(provenance):
    by_name = {}
    duplicates = set()
    for formula in provenance.get("formulas") or ():
        if not isinstance(formula, dict) or not formula.get("name"):
            continue
        key = str(formula["name"]).strip().casefold()
        if key in by_name:
            duplicates.add(key)
        by_name[key] = formula
    return by_name, duplicates


def validate_common_reference_group(
    kept_names: Sequence[str],
    formula_by_fold: Mapping[str, Mapping[str, object]],
    duplicate_formulas: set[str],
    requested_selected_reference: str,
    *,
    reference_pool: set[str] | None = None,
) -> str:
    """Verify all kept channels share one common reference and match the requested reference."""
    if not formula_by_fold:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_MONTAGE_NOT_FOUND",
            "导联快照缺少可验证的通道公式元数据，禁止求解源定位。",
        )
    seen_positives: set[str] = set()
    signatures: set[tuple[str, str, tuple[str, ...], tuple[float, ...]]] = set()
    for ch_name in kept_names:
        fold = ch_name.strip().casefold()
        if fold in duplicate_formulas or fold not in formula_by_fold:
            raise SourceLocalizationUnavailableError(
                "SOURCE_LOCALIZATION_REFERENCE_INVALID",
                f"通道 {ch_name} 缺少唯一可验证的导联公式。",
            )
        positive_key, sig = _reference_signature(ch_name, formula_by_fold[fold])
        if positive_key in seen_positives:
            raise SourceLocalizationUnavailableError(
                "SOURCE_LOCALIZATION_REFERENCE_INVALID",
                f"导联快照存在重复物理正端电极：{positive_key}。",
            )
        seen_positives.add(positive_key)
        signatures.add(sig)

    if len(signatures) != 1:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_REFERENCE_INVALID",
            "所选皮层通道未使用同一共同参考（存在混合参考或不同负端集合），禁止应用平均参考投影。",
        )

    kind, single_neg, negatives, weights = next(iter(signatures))
    # A display subset does not redefine the montage's average reference.
    average_pool = seen_positives if reference_pool is None else reference_pool
    if kind == "originalhardwarereference":
        verified_ref = "REF"
    elif kind == "channel":
        verified_ref = f"REF({single_neg})"
    elif set(negatives) == average_pool and len(set(weights)) == 1:
        verified_ref = "AVG"
    else:
        verified_ref = f"MEAN({','.join(negatives)})"

    req_norm = requested_selected_reference.strip().upper()
    aliases = {
        "CAR": "AVG", "AVERAGE": "AVG", "AVERAGE_REFERENCE": "AVG", "平均参考": "AVG",
        "ORIGINALHARDWAREREFERENCE": "REF", "HARDWARE_REF": "REF", "硬件参考": "REF",
    }
    req_norm = aliases.get(req_norm, req_norm)
    if req_norm.startswith("MEAN(") and req_norm.endswith(")"):
        labels = sorted(canonical_channel_key(label.strip()) for label in req_norm[5:-1].split(","))
        req_norm = f"MEAN({','.join(labels)})"
        if verified_ref == "AVG" and set(labels) == average_pool and len(labels) == len(average_pool):
            req_norm = "AVG"
    if req_norm != verified_ref:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_REFERENCE_CONFLICT",
            f"请求参考（{requested_selected_reference}）与导联快照实际参考（{verified_ref}）冲突。",
        )
    return verified_ref


def resolve_ordered_template_channels(
    recordings: Any,
    target_recording: Any,
    prepared_channel_names: list[str],
    requested_channels: list[str],
    requested_selected_reference: str,
) -> tuple[list[int], list[str], dict[str, str], list[str], str, str, str | None]:
    """Filter, order, and verify 19 standard cortical channels & common reference."""
    prepared_by_fold = {name.strip().casefold(): (idx, name) for idx, name in enumerate(prepared_channel_names)}
    scientific = {name.casefold() for name in scientific_channel_names(recordings, target_recording)}
    provenance_info = recordings.analysis_signal_provenance(target_recording)
    montage_sha = provenance_info.get("snapshot_sha256")
    formula_by_fold, duplicate_formulas = index_montage_formulas(provenance_info)

    storage_dir = getattr(recordings, "storage_dir", None)
    roles = (
        resolve_recording_roles(storage_dir, target_recording)
        if (storage_dir is not None and hasattr(target_recording, "extension"))
        else ()
    )
    roles_sig = str(role_fingerprint(storage_dir, target_recording) or "") if roles else ""
    non_primary = {r.name.strip().casefold() for r in roles if not r.identity.is_eeg_primary}

    rows = provenance_info.get("formulas") or ()
    outputs = getattr(target_recording, "channels", prepared_channel_names)
    if rows and not registered_spatial_sites(rows, outputs):
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_REFERENCE_INVALID", "模板源定位需要完整且可验证的共同参考，不能使用混合或双极导联。",
        )

    kept_indices: list[int] = []
    kept_names: list[str] = []
    label_map: dict[str, str] = {}
    excluded: list[str] = []
    seen_canonical: set[str] = set()

    for req_name in requested_channels:
        fold = req_name.strip().casefold()
        prep_match = prepared_by_fold.get(fold)
        if prep_match is None:
            excluded.append(req_name)
            continue
        prep_idx, prep_name = prep_match
        if (
            fold in non_primary
            or fold not in scientific
            or canonical_channel_key(prep_name) in NON_CORTICAL_CHANNEL_KEYS
        ):
            excluded.append(req_name)
            continue

        formula = formula_by_fold.get(fold)
        sensor_label = str(formula.get("positive") or prep_name) if formula is not None else prep_name
        canonical = canonicalize_template_sensor_name(sensor_label)
        if canonical is None:
            excluded.append(req_name)
            continue
        if canonical in seen_canonical:
            raise SourceLocalizationUnavailableError(
                "SOURCE_LOCALIZATION_DUPLICATE_ELECTRODE",
                f"模板源定位存在重复标准电极映射：{canonical}（{req_name}），禁止静默忽略或择一。",
            )
        seen_canonical.add(canonical)
        kept_indices.append(prep_idx)
        kept_names.append(prep_name)
        label_map[prep_name] = canonical

    if len(kept_names) != MIN_CORTICAL_CHANNELS:
        missing = "、".join(name for name in STANDARD_19_EEG_CHANNELS if name not in seen_canonical)
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_CHANNELS_INSUFFICIENT",
            f"有效标准 10-20 皮层电极必须为 {MIN_CORTICAL_CHANNELS} 个（当前 {len(kept_names)} 个），"
            f"缺少 {missing}。请选择保留完整电极的参考导联。",
        )

    verified_ref = validate_common_reference_group(
        kept_names, formula_by_fold, duplicate_formulas, requested_selected_reference
    )
    return (
        kept_indices,
        kept_names,
        label_map,
        excluded,
        roles_sig,
        verified_ref,
        str(montage_sha) if montage_sha else None,
    )
