"""Pure scientific contracts for signal structure, label parsing, and reference evidence.

This module intentionally has zero service, API, database, or filesystem dependencies.
Signal structure (unipolar / bipolar / auxiliary / unresolved) is orthogonal to
reference evidence (explicit / user_declared / label_hint / unknown / conflict).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re
from typing import Literal, Sequence

SignalStructureKind = Literal["unipolar", "bipolar", "auxiliary", "unresolved"]
ReferenceEvidenceStatus = Literal["explicit", "user_declared", "label_hint", "unknown", "conflict"]

VOLTAGE_UNIT_KEYS = frozenset({"v", "mv", "uv", "µv", "μv", "volt", "volts", "microvolt", "microvolts"})
_REFERENCE_HINT_TOKENS = frozenset({"REF", "AVG", "CAR", "A1", "A2", "M1", "M2"})
_EAR_REFERENCE_TOKENS = frozenset({"A1", "A2", "M1", "M2"})
_LEGACY_SITES = {"T7": "T3", "T8": "T4", "P7": "T5", "P8": "T6"}


_GROUND_TOKENS = frozenset({"GND", "GROUND"})
_MODALITY_PREFIX_RE = re.compile(r"^(?:EEG|E)\s+", re.IGNORECASE)
_EOG_RE = re.compile(r"^(?:EOG|LEOG|REOG|HEOG|VEOG|LOC|ROC)(?:[\s_-].*|\d.*|$)", re.IGNORECASE)
_ECG_RE = re.compile(r"^(?:P\s+)?(?:ECG|EKG)(?:[\s_-].*|\d.*|$)", re.IGNORECASE)
_EMG_RE = re.compile(r"^(?:EMG|CHIN|SUBMENTAL|LEG|TIB)(?:[\s_-].*|\d.*|$)", re.IGNORECASE)
_AUX_RE = re.compile(
    r"^(?:AUX|TRIG|TRIGGER|STATUS|GND|GROUND|REF|SPO2|HR|PULSE|RESP|SNORE|FLOW|PLETH|SAMPLECOUNTER|EVENT|MARKER)"
    r"(?:[\s_-].*|\d.*|$)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedSignalIdentity:
    """Orthogonal representation of a single raw channel's structure and hints."""

    raw_label: str
    structure: SignalStructureKind
    positive_electrode: str | None
    negative_electrode: str | None
    reference_hint: str | None
    reference_token_raw: str | None
    physiological_type: str
    raw_montage_label: str
    notes: tuple[str, ...] = ()

    def source_structure(self, column: int) -> dict[str, object]:
        """Persist the effective endpoints alongside the immutable source label."""
        return {
            "source_column": column, "raw_label": self.raw_label, "structure": self.structure,
            "positive_electrode": self.positive_electrode, "negative_electrode": self.negative_electrode,
            "reference_token_raw": self.reference_token_raw, "reference_hint": self.reference_hint,
        }


@dataclass(frozen=True)
class ReferenceEvidence:
    """Evaluated common-reference evidence across a recording's EEG source columns."""

    status: ReferenceEvidenceStatus
    reference_point: str | None
    shared_group_columns: tuple[int, ...]
    evidence_source: str
    conflicts: tuple[str, ...] = ()
    gnd_rejected: bool = False
    can_confirm_shared_reference: bool = False
    unavailable_reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "reference_point": self.reference_point,
            "shared_group_columns": list(self.shared_group_columns),
            "evidence_source": self.evidence_source,
            "conflicts": list(self.conflicts),
            "gnd_rejected": self.gnd_rejected,
            "can_confirm_shared_reference": self.can_confirm_shared_reference,
            "unavailable_reason": self.unavailable_reason,
        }


def electrode_site_key(site: str) -> str:
    """Identify one physical site across old and current temporal labels."""
    key = site.strip().upper()
    return _LEGACY_SITES.get(key, key)


def is_ground_label(label: str | None) -> bool:
    """Return True if label designates a ground electrode (never a valid reference)."""
    if not label:
        return False
    token = str(label).strip().upper()
    return token in _GROUND_TOKENS or token.startswith(("GND_", "GND-", "GROUND_", "GROUND-"))


@lru_cache(maxsize=1)
def _standard_site_map() -> dict[str, str]:
    from mne.channels import make_standard_montage

    mapping: dict[str, str] = {}
    for name in make_standard_montage("standard_1005").ch_names:
        mapping[name.upper()] = name
    for extra in ("CB1", "CB2", "T3", "T4", "T5", "T6", "A1", "A2", "M1", "M2"):
        mapping.setdefault(extra.upper(), extra)
    return mapping


@lru_cache(maxsize=1)
def standard_eeg_sites() -> frozenset[str]:
    """Return uppercase standard 10-05 sites plus legacy 10-20 and ear labels."""
    return frozenset(_standard_site_map().keys())


def canonical_site_name(token: str | None) -> str | None:
    """Return standard casing for a recognized electrode site, or None."""
    if not token:
        return None
    cleaned = str(token).strip()
    if not cleaned:
        return None
    return _standard_site_map().get(cleaned.upper())


def _is_voltage_unit(unit: str | None) -> bool:
    if unit is None:
        return True
    return str(unit).strip().casefold() in VOLTAGE_UNIT_KEYS


def _split_edited_electrode(edited_electrode: str | None) -> tuple[str | None, str | None]:
    if not edited_electrode:
        return None, None
    text = str(edited_electrode).strip()
    if not text or text == "未指定":
        return None, None
    for sep in ("/", "-"):
        if sep in text:
            left, _, right = text.partition(sep)
            if sep == "-" and right.strip().upper() in _REFERENCE_HINT_TOKENS | {"LE"}:
                return canonical_site_name(left), None
            positive, negative = canonical_site_name(left), canonical_site_name(right)
            if not positive or not negative or electrode_site_key(positive) == electrode_site_key(negative):
                return None, None
            return positive, negative
    return canonical_site_name(text), None


def _strip_modality_prefix(label: str) -> str:
    return _MODALITY_PREFIX_RE.sub("", label.strip(), count=1).strip()


def is_trigger_channel(label: str, native_type: str = "") -> bool:
    return native_type.casefold() == "stim" or bool(re.fullmatch(
        r"(?:STIM|STI|TRIG|TRIGGER|STATUS|MARKER|EVENT)(?:[ _-]*\d+)?", label.strip(), re.IGNORECASE))


def _classify_auxiliary(cleaned: str, native_type: str) -> str | None:
    prefix, _, rest = cleaned.partition(" ")
    if prefix.upper() in {"EOG", "ECG", "EKG", "EMG"} and rest.strip():
        return "ecg" if prefix.upper() == "EKG" else prefix.lower()
    if native_type in {"eog", "dedicated_eog", "ecg", "emg"}:
        return "dedicated_eog" if native_type == "dedicated_eog" else native_type
    if _EOG_RE.match(cleaned):
        return "eog"
    if _ECG_RE.match(cleaned):
        return "ecg"
    if _EMG_RE.match(cleaned):
        return "emg"
    if _AUX_RE.match(cleaned):
        return "unconfirmed"
    return None


def parse_signal_label(
    raw_label: str,
    *,
    edited_electrode: str | None = None,
    native_type: str = "eeg",
    unit: str = "uV",
) -> ParsedSignalIdentity:
    """Parse a raw channel label into orthogonal structure and reference hint fields.

    Key invariants:
    - Original bipolar labels (e.g. ``Fp1-F7``) remain ``bipolar`` even if renamed to ``Fp1``.
    - ``Fp1-LE`` preserves ``LE`` verbatim without assuming linked ears.
    - ``E FP1-Ref`` strips leading ``E `` prefix and keeps ``Ref`` as ``label_hint`` only.
    - ``CH001`` edited as ``Fp1`` becomes ``unipolar`` with ``reference_hint=None`` (unknown).
    - ``GND`` / ``GROUND`` is never treated as a valid reference.
    """
    original = str(raw_label).strip()
    native_folded = str(native_type or "").strip().casefold()
    if is_trigger_channel(original, native_folded):
        return ParsedSignalIdentity(original, "auxiliary", None, None, None, None, "stim", "事件信号")
    if not _is_voltage_unit(unit):
        return ParsedSignalIdentity(original, "auxiliary", None, None, None, None, "unconfirmed", "原始信号")

    aux_type = _classify_auxiliary(original, native_folded)
    if aux_type is not None:
        return ParsedSignalIdentity(original, "auxiliary", None, None, None, None, aux_type, "原始信号")

    body = _strip_modality_prefix(original)
    left_raw, sep, right_raw = body.partition("-")
    left_site = canonical_site_name(left_raw)
    right_trimmed = right_raw.strip()
    right_upper = right_trimmed.upper()
    right_site = canonical_site_name(right_trimmed) if sep else None
    edited = (edited_electrode or "").strip()
    corrected = bool(edited and edited.casefold() != original.casefold())
    edit_pos, edit_neg = _split_edited_electrode(edited) if corrected else (None, None)

    if (
        sep
        and left_site is not None
        and right_site is not None
        and left_site.upper() != right_site.upper()
        and right_upper not in _EAR_REFERENCE_TOKENS
        and left_site.upper() not in _EAR_REFERENCE_TOKENS
    ):
        pos_out, neg_out = left_site, right_site
        notes: tuple[str, ...] = ()
        if edit_pos and edit_neg and edit_pos.upper() != edit_neg.upper():
            pos_out, neg_out = edit_pos, edit_neg
        elif corrected:
            notes = ("original_bipolar_preserved",)
        return ParsedSignalIdentity(
            original, "bipolar", pos_out, neg_out, None, None, "eeg", f"{pos_out}-{neg_out} · 双极", notes
        )

    if corrected and left_site and (not edit_pos or edit_neg):
        return ParsedSignalIdentity(original, "unresolved", None, None, None, None, "unconfirmed",
                                    "待确认", ("invalid_single_electrode_mapping",))
    # A correction replaces the electrode, never the acquisition reference or source structure.
    if edit_pos and not edit_neg and (left_site or right_upper in _REFERENCE_HINT_TOKENS | {"LE", "GND", "GROUND"}):
        left_site = edit_pos
    if sep and left_site is not None:
        if right_upper == "LE":
            return ParsedSignalIdentity(
                original, "unipolar", left_site, None, "LE", right_trimmed, "eeg",
                f"{left_site}-LE · 参考待核实", ("le_token_preserved_verbatim",),
            )
        if right_upper in _GROUND_TOKENS:
            return ParsedSignalIdentity(
                original, "unipolar", left_site, None, "GND", right_trimmed, "eeg",
                f"{left_site} · GND 不能作参考", ("gnd_cannot_be_reference",),
            )
        if right_upper in _REFERENCE_HINT_TOKENS:
            return ParsedSignalIdentity(
                original, "unipolar", left_site, None, right_upper, right_trimmed, "eeg",
                f"{left_site} · 标签提示 {right_trimmed}",
            )

    if not sep and left_site is not None:
        return ParsedSignalIdentity(
            original, "unipolar", left_site, None, None, None, "eeg", f"{left_site} · 参考未知"
        )

    if edit_pos and edit_neg and edit_pos.upper() != edit_neg.upper():
        return ParsedSignalIdentity(
            original, "bipolar", edit_pos, edit_neg, None, None, "eeg",
            f"{edit_pos}-{edit_neg} · 双极", ("edited_from_unresolved",),
        )
    if edit_pos:
        return ParsedSignalIdentity(
            original, "unipolar", edit_pos, None, None, None, "eeg",
            f"{edit_pos} · 参考未知", ("edited_from_unresolved",),
        )

    return ParsedSignalIdentity(original, "unresolved", None, None, None, None, "unconfirmed", "原始信号")


def parse_signal_columns(
    raw_labels: Sequence[str], mapped_labels: Sequence[str], native_types: Sequence[str], units: Sequence[str],
) -> list[ParsedSignalIdentity]:
    """Parse aligned source columns, preserving their original reference evidence."""
    return [
        parse_signal_label(raw, edited_electrode=mapped, native_type=kind, unit=unit)
        for raw, mapped, kind, unit in zip(raw_labels, mapped_labels, native_types, units, strict=True)
    ]


def evaluate_reference_evidence(
    parsed_columns: Sequence[ParsedSignalIdentity],
    *,
    eeg_column_indices: Sequence[int],
    hardware_reference: str | None = None,
    hardware_ground: str | None = None,
    has_trusted_snapshot: bool = False,
    snapshot_source: str | None = None,
    user_declared_shared: bool = False,
) -> ReferenceEvidence:
    """Evaluate common-reference eligibility without fabricating unknown facts."""
    group = tuple(int(idx) for idx in eeg_column_indices)
    hw_ref = str(hardware_reference).strip() if hardware_reference else None
    hw_gnd = str(hardware_ground).strip() if hardware_ground else None

    if is_ground_label(hw_ref) or (hw_ref and hw_gnd and hw_ref.casefold() == hw_gnd.casefold()):
        return ReferenceEvidence(
            "conflict", None, group, snapshot_source or "hardware_metadata",
            ("ground_cannot_be_reference",), True, False, "ground_cannot_be_reference",
        )

    if has_trusted_snapshot:
        if user_declared_shared:
            return ReferenceEvidence(
                "conflict", hw_ref, group, snapshot_source or "acquisition_snapshot",
                ("user_declaration_conflicts_with_trusted_snapshot",), False, False,
                "user_declaration_conflicts_with_trusted_snapshot",
            )
        if hw_ref:
            return ReferenceEvidence(
                "explicit", hw_ref, group, snapshot_source or "acquisition_snapshot", (), False, False, None
            )

    if len(group) < 2:
        return ReferenceEvidence(
            "unknown", None, group, "none", (), False, False, "insufficient_eeg_channels"
        )

    gnd_cols = [idx for idx in group if parsed_columns[idx].reference_hint == "GND"]
    if gnd_cols:
        return ReferenceEvidence(
            "conflict", None, group, "channel_label_hint",
            tuple(f"col:{idx}:gnd_cannot_be_reference" for idx in gnd_cols),
            True, False, "ground_cannot_be_reference",
        )

    bipolar_cols = [idx for idx in group if parsed_columns[idx].structure == "bipolar"]
    if bipolar_cols:
        unipolar_cols = [idx for idx in group if parsed_columns[idx].structure == "unipolar"]
        if unipolar_cols:
            return ReferenceEvidence(
                "conflict", None, group, "channel_structure",
                ("mixed_bipolar_and_unipolar_sources",), False, False, "mixed_bipolar_and_unipolar_sources",
            )
        return ReferenceEvidence(
            "unknown", None, group, "channel_structure",
            (), False, False, "bipolar_source_columns_present",
        )

    unresolved_cols = [idx for idx in group if parsed_columns[idx].structure != "unipolar"
                       or not parsed_columns[idx].positive_electrode]
    if unresolved_cols:
        return ReferenceEvidence(
            "unknown", None, group, "none", (), False, False, "unresolved_eeg_channels"
        )

    sites = [electrode_site_key(parsed_columns[idx].positive_electrode) for idx in group]
    if len(set(sites)) != len(sites):
        return ReferenceEvidence(
            "conflict", None, group, "channel_structure",
            ("duplicate_electrode_roles",), False, False, "duplicate_electrode_roles",
        )
    hints = {parsed_columns[idx].reference_hint or "" for idx in group}
    if len(hints) > 1:
        hint_desc = ",".join(sorted(h if h else "<none>" for h in hints))
        return ReferenceEvidence(
            "conflict", None, group, "channel_label_hint",
            (f"mixed_reference_hints:{hint_desc}",), False, False, "mixed_reference_hints",
        )

    only_hint = next(iter(hints))
    if user_declared_shared:
        return ReferenceEvidence(
            "user_declared", None, group, "session_user_confirmation", (), False, True, None
        )
    if only_hint:
        return ReferenceEvidence(
            "label_hint", None, group, "channel_label_hint", (), False, True, "shared_reference_unconfirmed"
        )
    return ReferenceEvidence(
        "unknown", None, group, "none", (), False, True, "shared_reference_unknown"
    )
