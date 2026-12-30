"""Unified derived montage formula validation and builder (raw, AVG, linked ears, bipolar, custom).

All derivations validate source columns, structure (no double re-referencing from
bipolar sources), reference compatibility, GND exclusion, cycles, and duplicate outputs.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

from app.scientific.contracts.signal_input_identity import (
    ParsedSignalIdentity,
    ReferenceEvidence,
    electrode_site_key,
    is_ground_label,
)
from app.services.recordings.acquisition_analysis_signals import (
    AcquisitionSignal, AcquisitionSignalView, _materialize_template_positions,
)

LONGITUDINAL_BIPOLAR_PAIRS: tuple[tuple[str, str], ...] = (
    ("Fp1", "F7"), ("F7", "T3"), ("T3", "T5"), ("T5", "O1"),
    ("Fp1", "F3"), ("F3", "C3"), ("C3", "P3"), ("P3", "O1"),
    ("Fp2", "F4"), ("F4", "C4"), ("C4", "P4"), ("P4", "O2"),
    ("Fp2", "F8"), ("F8", "T4"), ("T4", "T6"), ("T6", "O2"),
    ("Fz", "Cz"), ("Cz", "Pz"),
)

TRANSVERSE_BIPOLAR_PAIRS: tuple[tuple[str, str], ...] = (
    ("F7", "Fp1"), ("Fp1", "Fp2"), ("Fp2", "F8"),
    ("F7", "F3"), ("F3", "Fz"), ("Fz", "F4"), ("F4", "F8"),
    ("T3", "C3"), ("C3", "Cz"), ("Cz", "C4"), ("C4", "T4"),
    ("T5", "P3"), ("P3", "Pz"), ("Pz", "P4"), ("P4", "T6"),
    ("T5", "O1"), ("O1", "O2"), ("O2", "T6"),
)



@dataclass(frozen=True)
class DerivedFormulaSpec:
    name: str
    positive: str
    negatives: tuple[str, ...] = ()
    negative_kind: str = "originalhardwarereference"
    weights: tuple[float, ...] = ()


def _index_unipolar_sources(
    parsed_columns: Sequence[ParsedSignalIdentity],
    labels: Sequence[str],
    *,
    eeg_indices: Sequence[int],
    bad_channels: frozenset[str],
) -> tuple[dict[str, tuple[int, str, ParsedSignalIdentity]], set[str]]:
    by_site: dict[str, tuple[int, str, ParsedSignalIdentity]] = {}
    duplicates: set[str] = set()
    for idx in eeg_indices:
        parsed = parsed_columns[idx]
        if parsed.structure != "unipolar" or not parsed.positive_electrode:
            continue
        label = labels[idx]
        if label.casefold() in bad_channels or parsed.positive_electrode.casefold() in bad_channels:
            continue
        key = electrode_site_key(parsed.positive_electrode)
        if key in by_site:
            duplicates.add(key)
        else:
            by_site[key] = (idx, label, parsed)
    for dup in duplicates:
        by_site.pop(dup, None)
    return by_site, duplicates


def _formula_dict(signal: AcquisitionSignal) -> dict[str, object]:
    item: dict[str, object] = {
        "name": signal.name,
        "positive": signal.positive,
        "negative_kind": signal.kind,
        "negative_labels": list(signal.negatives),
    }
    if signal.weights:
        item["negative_weights"] = list(signal.weights)
    return item


def _build_view_entry(
    montage_id: str,
    label: str,
    signals: Sequence[AcquisitionSignal],
    source_mapping: dict[str, dict[str, object]],
    *,
    reference_evidence: ReferenceEvidence,
    snapshot_source: str,
    derivation_kind: str,
    average_labels: Sequence[str] = (),
    available: bool = True,
    unavailable_reason: str | None = None,
) -> dict[str, object]:
    digest = hashlib.sha256(
        json.dumps(
            {
                "id": montage_id,
                "derivation_kind": derivation_kind,
                "signals": [_formula_dict(s) for s in signals],
                "source_mapping": source_mapping,
                "average_labels": list(average_labels),
            },
            sort_keys=True,
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()
    outputs = [
        {
            "id": s.name,
            "label": s.name,
            "role": s.positive,
            "source_mapping": source_mapping.get(s.positive, {}),
            "formula": {
                "positive": s.positive,
                "negative_kind": s.kind,
                "negative_labels": list(s.negatives),
                **({"negative_weights": list(s.weights)} if s.weights else {}),
            },
            "unit": "V",
            "available": available,
            "unavailable_reason": unavailable_reason,
        }
        for s in signals
    ]
    map_positions = {s.positive: {"enabled": True} for s in signals if s.kind in {"mean", "specifiedpair"}}
    _materialize_template_positions(map_positions)
    return {
        "id": montage_id,
        "revision": "derived-montage-v1",
        "fingerprint": digest,
        "label": label,
        "derivation_kind": derivation_kind,
        "is_acquisition_default": False,
        "available": available,
        "unavailable_reason": unavailable_reason,
        "outputs": outputs,
        "source_mapping": source_mapping,
        "formulas": [_formula_dict(s) for s in signals],
        "average_reference_labels": list(average_labels),
        "hardware_reference": reference_evidence.reference_point,
        "hardware_ground": None,
        "map_positions": map_positions,
        "snapshot_source": snapshot_source,
        "source_profile_id": montage_id,
    }


def _source_entry(index: int, columns: Sequence[Mapping[str, Any]] | None) -> dict[str, object]:
    """Preserve source coordinates when device and stream numbering differ."""
    column = columns[index] if columns is not None else {}
    return {"native_channel_index": column.get("native_channel_index", index),
            "stream_index": column.get("stream_index", index), "unit": "V", "kind": "reference"}


def validate_custom_derived_formulas(
    specs: Sequence[Mapping[str, Any]],
    parsed_columns: Sequence[ParsedSignalIdentity],
    labels: Sequence[str],
    *,
    eeg_indices: Sequence[int],
    bad_channels: Sequence[str] = (),
    require_shared_reference: bool = True,
    reference_evidence: ReferenceEvidence | None = None,
    source_columns: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[tuple[AcquisitionSignal, ...], dict[str, dict[str, object]]]:
    """Validate custom derived montage formulas against source columns.

    Rejects cycles, duplicate output names/formulas, GND references, missing/bad
    members, ambiguous source columns, and double re-referencing from bipolar inputs.
    """
    if not specs:
        raise ValueError("DERIVED_MONTAGE_EMPTY: 自定义导联公式不能为空")
    if require_shared_reference and reference_evidence is not None:
        if reference_evidence.status not in {"explicit", "user_declared"}:
            raise ValueError(
                f"DERIVED_MONTAGE_REFERENCE_UNVERIFIED: 尚未确认共同参考（当前状态：{reference_evidence.status}）"
            )

    bad_set = frozenset(name.strip().casefold() for name in bad_channels if name and name.strip())
    by_label: dict[str, list[tuple[int, str, ParsedSignalIdentity]]] = {}
    for idx in eeg_indices:
        parsed = parsed_columns[idx]
        lbl = labels[idx]
        by_label.setdefault(lbl.casefold(), []).append((idx, lbl, parsed))
        if parsed.positive_electrode and parsed.structure == "unipolar":
            by_label.setdefault(electrode_site_key(parsed.positive_electrode).casefold(), []).append((idx, lbl, parsed))

    derived_output_names = {
        str(s.get("name", "")).strip().casefold()
        for s in specs
        if str(s.get("name", "")).strip()
        and str(s.get("negative_kind", "originalhardwarereference")).strip().casefold() != "originalhardwarereference"
    }
    signals: list[AcquisitionSignal] = []
    source_mapping: dict[str, dict[str, object]] = {}
    seen_names: set[str] = set()
    seen_formulas: set[tuple[str, str, tuple[str, ...], tuple[float, ...]]] = set()

    def _resolve_source(token: str) -> tuple[int, str, ParsedSignalIdentity]:
        cleaned = str(token).strip()
        if not cleaned:
            raise ValueError("DERIVED_MONTAGE_SOURCE_MISSING: 存在空的电极引用")
        if is_ground_label(cleaned):
            raise ValueError("DERIVED_MONTAGE_GND_FORBIDDEN: GND 不能作为参考或计算源")
        if cleaned.casefold() in derived_output_names:
            raise ValueError(f"DERIVED_MONTAGE_CYCLE: 检测到循环或衍生间依赖（{cleaned}）")
        candidates = by_label.get(electrode_site_key(cleaned).casefold()) or []
        unique = {idx: (idx, lbl, parsed) for idx, lbl, parsed in candidates}
        if len(unique) != 1:
            if not unique:
                raise ValueError(f"DERIVED_MONTAGE_SOURCE_MISSING: 缺少可用源电极 {cleaned}")
            raise ValueError(f"DERIVED_MONTAGE_SOURCE_AMBIGUOUS: 源电极 {cleaned} 映射到多列")
        idx, lbl, parsed = next(iter(unique.values()))
        if parsed.structure == "bipolar":
            raise ValueError(f"DERIVED_MONTAGE_DOUBLE_REREFERENCE: 禁止对原始双极通道 {lbl} 再次重参考或派生")
        if parsed.structure != "unipolar":
            raise ValueError(f"DERIVED_MONTAGE_SOURCE_INVALID: 通道 {lbl} 不是可派生的单端 EEG")
        if lbl.casefold() in bad_set or (parsed.positive_electrode and parsed.positive_electrode.casefold() in bad_set):
            raise ValueError(f"DERIVED_MONTAGE_BAD_REFERENCE: 依赖电极 {lbl} 已被标坏")
        return idx, lbl, parsed

    for row in specs:
        name = str(row.get("name", "")).strip()
        if not name or name.casefold() in seen_names:
            raise ValueError(f"DERIVED_MONTAGE_DUPLICATE_OUTPUT: 输出名称为空或重复（{name!r}）")
        seen_names.add(name.casefold())

        pos_idx, pos_label, _ = _resolve_source(str(row.get("positive", "")))
        neg_kind = str(row.get("negative_kind", "originalhardwarereference")).strip().casefold()
        raw_negs = list(row.get("negative_labels") or row.get("negatives") or [])
        raw_weights = tuple(float(w) for w in (row.get("negative_weights") or row.get("weights") or ()))

        neg_labels: list[str] = []
        seen_neg_idx: set[int] = set()
        for neg in raw_negs:
            n_idx, n_label, _ = _resolve_source(str(neg))
            if neg_kind != "mean" and n_idx == pos_idx:
                raise ValueError(f"DERIVED_MONTAGE_SELF_REFERENCE: {name} 的正负端不能相同")
            if n_idx in seen_neg_idx:
                raise ValueError(f"DERIVED_MONTAGE_DUPLICATE_REF: {name} 包含重复参考电极 {n_label}")
            seen_neg_idx.add(n_idx)
            neg_labels.append(n_label)
            source_mapping[n_label] = _source_entry(n_idx, source_columns)

        if neg_kind == "originalhardwarereference" and neg_labels:
            raise ValueError(f"DERIVED_MONTAGE_INVALID_KIND: {name} 硬件参考不能包含负端列表")
        if neg_kind == "channel" and len(neg_labels) != 1:
            raise ValueError(f"DERIVED_MONTAGE_INVALID_KIND: {name} 双极/单参考必须恰好有 1 个负端")
        if neg_kind == "specifiedpair" and len(neg_labels) != 2:
            raise ValueError(f"DERIVED_MONTAGE_INVALID_KIND: {name} 双耳/双点参考必须恰好有 2 个负端")
        if neg_kind == "mean" and len(neg_labels) < 2:
            raise ValueError(f"DERIVED_MONTAGE_INVALID_KIND: {name} 平均参考至少需要 2 个参考电极")
        if neg_kind not in {"originalhardwarereference", "channel", "specifiedpair", "mean"}:
            raise ValueError(f"DERIVED_MONTAGE_INVALID_KIND: 不支持的参考类型 {neg_kind}")

        weights: tuple[float, ...] = ()
        if raw_weights:
            if len(raw_weights) != len(neg_labels) or any(not math.isfinite(w) for w in raw_weights):
                raise ValueError(f"DERIVED_MONTAGE_INVALID_WEIGHTS: {name} 权重无效")
            if not math.isclose(sum(raw_weights), 1.0, rel_tol=1e-6, abs_tol=1e-6):
                raise ValueError(f"DERIVED_MONTAGE_INVALID_WEIGHTS: {name} 负端权重之和必须为 1.0")
            weights = raw_weights

        norm_weights = weights or ((1.0 / len(neg_labels),) * len(neg_labels) if neg_labels else ())
        formula_key = (
            pos_label.casefold(),
            neg_kind,
            tuple(n.casefold() for n in neg_labels),
            tuple(round(w, 12) for w in norm_weights),
        )
        if formula_key in seen_formulas:
            raise ValueError(f"DERIVED_MONTAGE_DUPLICATE_FORMULA: 存在重复导联公式（{name}）")
        seen_formulas.add(formula_key)

        source_mapping[pos_label] = _source_entry(pos_idx, source_columns)
        signals.append(AcquisitionSignal(name, pos_label, tuple(neg_labels), neg_kind, weights))

    return tuple(signals), source_mapping


def build_standard_derived_options(
    parsed_columns: Sequence[ParsedSignalIdentity],
    labels: Sequence[str],
    *,
    eeg_indices: Sequence[int],
    reference_evidence: ReferenceEvidence,
    bad_channels: Sequence[str] = (),
    recording_id: str = "",
    snapshot_source: str = "import_user_confirmation",
    source_columns: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[dict[str, object], ...]:
    """Build catalog descriptions for AVG, linked ears, longitudinal, and transverse bipolar."""
    bad_set = frozenset(name.strip().casefold() for name in bad_channels if name and name.strip())
    by_site, duplicates = _index_unipolar_sources(parsed_columns, labels, eeg_indices=eeg_indices, bad_channels=bad_set)
    source_mapping = {
        lbl: _source_entry(idx, source_columns)
        for idx, lbl, _ in by_site.values()
    }
    ref_ok = not duplicates and reference_evidence.status in {"explicit", "user_declared"}
    ref_reason = None if ref_ok else (reference_evidence.unavailable_reason or "shared_reference_unconfirmed")
    if duplicates:
        ref_reason = "duplicate_electrode_roles"

    entries: list[dict[str, object]] = []
    # 1. Average reference (AVG)
    avg_items = list(by_site.values())
    avg_labels = [lbl for _, lbl, _ in avg_items]
    if len(avg_items) >= 2 and not duplicates:
        signals = [AcquisitionSignal(f"{lbl}-AVG", lbl, tuple(avg_labels), "mean") for _, lbl, _ in avg_items]
        entries.append(_build_view_entry(
            f"derived-avg-{recording_id}", "平均参考 (AVG)", signals, source_mapping,
            reference_evidence=reference_evidence, snapshot_source=snapshot_source,
            derivation_kind="average", average_labels=avg_labels,
            available=ref_ok, unavailable_reason=ref_reason,
        ))
    else:
        entries.append(_build_view_entry(
            f"derived-avg-{recording_id}", "平均参考 (AVG)", (), source_mapping,
            reference_evidence=reference_evidence, snapshot_source=snapshot_source,
            derivation_kind="average", available=False,
            unavailable_reason="duplicate_electrode_roles" if duplicates else "insufficient_unipolar_channels",
        ))

    # 2. Linked ears: (M1+M2)/2 or (A1+A2)/2 — never silently degrade to single ear!
    ear_pair = None
    ear_reason = None
    for left, right in (("M1", "M2"), ("A1", "A2")):
        l_src, r_src = by_site.get(left), by_site.get(right)
        if l_src and r_src:
            ear_pair = (l_src, r_src)
            break
        if bool(l_src) != bool(r_src):
            missing = right if l_src else left
            ear_reason = f"required_reference_member_missing:{missing}"
    if ear_pair is not None:
        (_, l_lbl, _), (_, r_lbl, _) = ear_pair
        ear_labels = (l_lbl, r_lbl)
        signals = [
            AcquisitionSignal(f"{lbl}-({l_lbl},{r_lbl})", lbl, ear_labels, "specifiedpair")
            for _, lbl, _ in avg_items if lbl not in ear_labels
        ]
        entries.append(_build_view_entry(
            f"derived-ears-{recording_id}", f"双耳参考 ({l_lbl}+{r_lbl})/2", signals, source_mapping,
            reference_evidence=reference_evidence, snapshot_source=snapshot_source,
            derivation_kind="linked_ears", available=ref_ok and bool(signals),
            unavailable_reason=ref_reason if not ref_ok else (None if signals else "insufficient_unipolar_channels"),
        ))
    else:
        entries.append(_build_view_entry(
            f"derived-ears-{recording_id}", "双耳参考 (M1+M2)/2", (), source_mapping,
            reference_evidence=reference_evidence, snapshot_source=snapshot_source,
            derivation_kind="linked_ears", available=False,
            unavailable_reason=ear_reason or "required_reference_member_missing:M1,M2",
        ))

    # 3. Longitudinal & transverse bipolar
    for mode_id, mode_label, pairs in (
        ("longitudinal_bipolar", "纵向双极 (Longitudinal Bipolar)", LONGITUDINAL_BIPOLAR_PAIRS),
        ("transverse_bipolar", "横向双极 (Transverse Bipolar)", TRANSVERSE_BIPOLAR_PAIRS),
    ):
        built: list[AcquisitionSignal] = []
        for pos, neg in pairs:
            p_src = by_site.get(electrode_site_key(pos))
            n_src = by_site.get(electrode_site_key(neg))
            if p_src and n_src and p_src[0] != n_src[0]:
                built.append(AcquisitionSignal(f"{p_src[1]}-{n_src[1]}", p_src[1], (n_src[1],), "channel"))
        entries.append(_build_view_entry(
            f"derived-{mode_id}-{recording_id}", mode_label, built, source_mapping,
            reference_evidence=reference_evidence, snapshot_source=snapshot_source,
            derivation_kind=mode_id, available=ref_ok and bool(built),
            unavailable_reason=ref_reason if not ref_ok else (None if built else "required_bipolar_pair_missing"),
        ))

    return tuple(entries)
