"""Unified recording input-state assembly and session-scoped shared-reference orchestration."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Mapping, Sequence

from app.scientific.contracts.signal_input_identity import (
    ReferenceEvidence,
    evaluate_reference_evidence,
    parse_signal_columns,
)
from app.services.recordings.channel_presentation import (
    read_channel_presentation,
    save_channel_presentation,
)
from app.services.recordings.derived_montage_engine import (
    build_standard_derived_options,
    validate_custom_derived_formulas,
)
from app.services.recordings.imported_analysis_signals import (
    imported_montage_catalogue_with_status,
)
from app.services.recordings.source_column_labels import imported_source_channel_labels
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
)
from app.services.recordings.shared_reference_sessions import SharedReferenceError


def _load_snapshot_dict(recording) -> dict[str, Any]:
    raw = getattr(recording, "import_channel_configuration_snapshot_json", None)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}


def _source_labels_and_mapping(recordings, recording):
    """Resolve source slots independently of projected channels and hardware indexes."""
    if recording.extension == ".wpf":
        directory = recording.stored_name.split(":", 1)[1]
        facts = recordings._wpf_recording_facts.get(directory, recording.source_sha256)
        sources = [facts.channels[i] for i in facts.eeg_indexes]
        labels = tuple(ch.label for ch in sources)
        native = {i: ch.native_channel_index if ch.native_channel_index is not None else ch.stream_index
                  for i, ch in enumerate(sources)}
        streams = tuple(ch.stream_index for ch in sources)
        return labels, labels, ("eeg",) * len(labels), ("V",) * len(labels), native, streams
    raw_labels = tuple(recording.raw_channel_labels or recording.channels)
    raw_types = tuple(recording.channel_types) if len(recording.channel_types) == len(raw_labels) else ("eeg",) * len(raw_labels)
    raw_units = tuple(recording.channel_units) if len(recording.channel_units) == len(raw_labels) else ("uV",) * len(raw_labels)
    if (
        getattr(recording, "extension", "") in {".edf", ".bdf"}
        and getattr(recording, "import_channel_configuration_snapshot_json", None)
        and getattr(recording, "import_channel_column_mapping_json", None)
    ):
        try:
            display_labels = imported_source_channel_labels(recording)
            mapping_rows = json.loads(recording.import_channel_column_mapping_json)
            native_by_col = {int(row["source_column"]): int(row["native_channel_index"]) for row in mapping_rows}
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            raise ValueError("CHANNEL_IDENTITY_INVALID: 无法验证导入通道映射") from exc
    else:
        display_labels = tuple(recording.channels) if len(recording.channels) == len(raw_labels) else raw_labels
        native_by_col = {idx: idx for idx in range(len(raw_labels))}
    return raw_labels, display_labels, raw_types, raw_units, native_by_col, range(len(raw_labels))


def _has_trusted_snapshot(recording) -> bool:
    if str(getattr(recording, "stored_name", "")).startswith("wpf-montage:"):
        return True
    return bool(
        getattr(recording, "import_montage_configuration_snapshot_json", None)
        or getattr(recording, "import_acquisition_montage_snapshot_json", None)
    )


def _evaluate_columns_and_reference(
    recordings,
    recording,
    *,
    user_declared_shared: bool = False,
) -> tuple[list[dict[str, Any]], list[Any], tuple[str, ...], list[int], ReferenceEvidence, str | None, dict[str, Any] | None]:
    raw_labels, display_labels, raw_types, raw_units, native_by_col, streams = _source_labels_and_mapping(recordings, recording)
    snapshot = _load_snapshot_dict(recording)
    conversion_provenance = snapshot.get("ConversionProvenance") if isinstance(snapshot.get("ConversionProvenance"), dict) else None
    presentation = read_channel_presentation(recordings.storage_dir, recording.id, recording.source_sha256)
    review_rows = snapshot.get("ImportReview") if isinstance(snapshot.get("ImportReview"), list) else []

    roles = resolve_recording_roles(recordings.storage_dir, recording)
    role_by_col = {r.source_column: r for r in roles}
    if recording.extension == ".wpf":
        role_by_col = {i: role_by_col[native] for i, native in native_by_col.items() if native in role_by_col}
    role_fp = role_fingerprint(recordings.storage_dir, recording)

    eeg_indices = [
        i for i in range(len(raw_labels))
        if i in role_by_col and role_by_col[i].identity.is_eeg_primary
    ]
    effective_labels = [name if i in role_by_col and role_by_col[i].identity.is_eeg_primary else raw_labels[i]
                        for i, name in enumerate(display_labels)]
    parsed_columns = parse_signal_columns(raw_labels, effective_labels, raw_types, raw_units)
    has_trusted = _has_trusted_snapshot(recording)
    hw_ref = snapshot.get("HardwareReferenceElectrodeLocation")
    hw_gnd = snapshot.get("HardwareGroundElectrodeLocation")
    snapshot_source = "acquisition" if str(getattr(recording, "stored_name", "")).startswith("wpf-montage:") else (
        "import_snapshot" if has_trusted else None
    )
    if str(getattr(recording, "stored_name", "")).startswith("wpf-montage:") and recording.montage_catalogue:
        first_cat = recording.montage_catalogue[0]
        hw_ref = first_cat.get("hardware_reference") or hw_ref
        hw_gnd = first_cat.get("hardware_ground") or hw_gnd

    declaration = snapshot.get("ImportReferenceDeclaration")
    declared_at_import = (
        not has_trusted and isinstance(declaration, dict) and bool(recording.source_sha256)
        and declaration.get("source_sha256") == recording.source_sha256
        and declaration.get("eeg_columns") == eeg_indices
    )
    evidence = evaluate_reference_evidence(
        parsed_columns,
        eeg_column_indices=eeg_indices,
        hardware_reference=hw_ref,
        hardware_ground=hw_gnd,
        has_trusted_snapshot=has_trusted,
        snapshot_source=snapshot_source,
        user_declared_shared=declared_at_import or user_declared_shared,
    )
    if declared_at_import and evidence.status == "user_declared":
        evidence = replace(evidence, evidence_source="import_user_declaration", can_confirm_shared_reference=False)
    elif recording.extension == ".wpf" or has_trusted:
        evidence = replace(evidence, can_confirm_shared_reference=False)

    columns_dto: list[dict[str, Any]] = []
    device = conversion_provenance.get("source_columns", []) if (
        conversion_provenance and conversion_provenance.get("source_format") == "wpf_raw"
    ) else []
    for i in range(len(raw_labels)):
        parsed = parsed_columns[i]
        source = device[i] if device else None
        role = role_by_col.get(i)
        pres = presentation.get(i, {})
        rev_row = review_rows[i] if i < len(review_rows) and isinstance(review_rows[i], dict) else {}
        show_in_review = pres.get("show_in_review", rev_row.get("ShowInReview", True))
        display_order = pres.get("display_order", i)
        columns_dto.append({
            "source_column": i,
            "native_channel_index": native_by_col.get(i, i),
            "stream_index": streams[i],
            "acquisition_native_channel_index": source["native"] if source else None,
            "acquisition_stream_index": source["stream"] if source else None,
            "acquisition_label": source["label"] if source else None,
            "acquisition_kind": source["kind"] if source else None,
            "raw_label": raw_labels[i],
            "display_label": rev_row.get("DisplayName") or display_labels[i],
            "electrode_label": parsed.positive_electrode if i in eeg_indices and parsed.structure == "unipolar" else None,
            "positive_electrode": parsed.positive_electrode if i in eeg_indices else None,
            "negative_electrode": parsed.negative_electrode if i in eeg_indices else None,
            "signal_structure": parsed.structure,
            "reference_hint": parsed.reference_hint,
            "reference_token_raw": parsed.reference_token_raw,
            "raw_montage_label": parsed.raw_montage_label,
            "unit": raw_units[i],
            "physiological_type": role.identity.primary_type if role else parsed.physiological_type,
            "identity_source": role.identity_source if role else "unconfirmed",
            "show_in_review": bool(show_in_review),
            "display_order": int(display_order),
            "color": pres.get("color"),
            "notes": list(parsed.notes),
        })
    return columns_dto, parsed_columns, display_labels, eeg_indices, evidence, role_fp, conversion_provenance


def get_recording_input_state(recordings, recording_id: str) -> dict[str, Any]:
    return assemble_input_state(recordings, recordings.require_recording(recording_id))


def assemble_input_state(recordings, recording, *, preview=False):
    roles_fp = role_fingerprint(recordings.storage_dir, recording)
    active = None if preview else recordings._shared_reference_sessions.active_confirmation(recording, role_fingerprint=roles_fp)
    rev = active.selection_revision if active else recordings._shared_reference_sessions.selection_revision(recording.id)

    columns_dto, parsed_columns, display_labels, eeg_indices, evidence, role_fp, conv_prov = (
        _evaluate_columns_and_reference(
            recordings, recording, user_declared_shared=(active is not None)
        )
    )
    durable = evidence.evidence_source == "import_user_declaration"

    if str(recording.stored_name).startswith("wpf-montage:"):
        directory = recording.stored_name.removeprefix("wpf-montage:")
        catalogue, cat_status, cat_reason = recordings._analysis_montage_snapshots.catalogue_with_status(
            recording.id, directory
        )
        derived_options: tuple[dict[str, object], ...] = ()
    elif recording.extension == ".wpf":
        catalogue, cat_status, cat_reason = (), "no_acquisition_catalogue", None
        derived_options = ()
    else:
        catalogue, cat_status, cat_reason = imported_montage_catalogue_with_status(recording)
        derived_options = (
            ()
            if _has_trusted_snapshot(recording) or cat_status == "damaged" or not catalogue
            else build_standard_derived_options(
                parsed_columns,
                display_labels,
                eeg_indices=eeg_indices,
                reference_evidence=evidence,
                recording_id=recording.id,
                snapshot_source="import_derived",
                source_columns=columns_dto,
            )
        )

    if recording.extension in {".edf", ".bdf"} and not _has_trusted_snapshot(recording):
        import hashlib

        def scoped(entry):
            identity = (recording.id, recording.source_sha256, roles_fp, entry["fingerprint"],
                        "import_user_declaration" if durable else active.confirmation_id if active else None,
                        None if durable else rev)
            digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            return {**entry, "id": "input-" + digest, "source_profile_id": "input-" + digest,
                    "fingerprint": digest, "selection_revision": None if durable else rev,
                    "reference_basis": evidence.evidence_source}

        if durable:
            catalogue = tuple(scoped({**item, "label": "原始导联", "is_acquisition_default": False,
                                      "snapshot_source": "import_reference_declaration"}) for item in catalogue)
        elif active:
            catalogue = tuple(scoped(item) for item in catalogue)
        derived_options = tuple(scoped(item) for item in derived_options)
    return {
        "schema_version": "recording-input-state-v1",
        "recording_id": recording.id,
        "source_sha256": recording.source_sha256,
        "extension": recording.extension,
        "selection_revision": rev,
        "role_fingerprint": role_fp,
        "has_trusted_snapshot": _has_trusted_snapshot(recording),
        "reference_evidence": evidence.to_dict(),
        "active_confirmation": active.to_dict() if active is not None else None,
        "montage_catalogue_status": cat_status,
        "montage_catalogue_reason": cat_reason,
        "montage_catalogue": list(catalogue),
        "derived_options": list(derived_options),
        "columns": columns_dto,
        "conversion_provenance": conv_prov,
    }


def resolve_input_view(recordings, recording, montage_id):
    from app.services.recordings.acquisition_analysis_signals import AcquisitionSignal, AcquisitionSignalView
    from app.services.recordings.imported_analysis_signals import _common_input_option

    current = recordings.require_recording(recording.id)
    entry = next((m for m in current.montage_catalogue if m["id"] == montage_id and m["available"]), None)
    if not entry or not montage_id.startswith("input-") or current.source_sha256 != recording.source_sha256:
        raise ValueError("ANALYSIS_MONTAGE_STALE: 导联未确认或选择已失效，请重新选择")
    if not entry.get("derivation_kind"):
        base = _common_input_option(current)
        signals, provenance = base.signals, base.provenance
    else:
        signals = tuple(AcquisitionSignal(row["name"], row["positive"], tuple(row["negative_labels"]),
                                          row["negative_kind"], tuple(row.get("negative_weights", ())))
                        for row in entry["formulas"])
        provenance = {"signal_mode": "acquisition_montage", "analysis_reference": entry["derivation_kind"],
                      "projection_version": entry["revision"]}
    return AcquisitionSignalView(signals, {**provenance, **entry, "montage_id": montage_id,
        "montage_revision": entry["revision"],
        "montage_label": entry["label"], "snapshot_sha256": entry["fingerprint"]})


def confirm_shared_reference(
    recordings,
    recording_id: str,
    *,
    expected_source_sha256: str | None = None,
    expected_role_fingerprint: str | None = None,
    expected_selection_revision: int | None = None,
) -> dict[str, Any]:
    recording = recordings.require_recording(recording_id)
    role_fp = role_fingerprint(recordings.storage_dir, recording)
    _, _, _, _, evidence, _, _ = _evaluate_columns_and_reference(
        recordings, recording, user_declared_shared=False
    )
    confirmation = recordings._shared_reference_sessions.confirm(
        recording,
        role_fingerprint=role_fp,
        reference_evidence=evidence,
        has_trusted_snapshot=_has_trusted_snapshot(recording),
        expected_source_sha256=expected_source_sha256,
        expected_role_fingerprint=expected_role_fingerprint,
        expected_selection_revision=expected_selection_revision,
    )
    recordings.invalidate_recording(recording.id)
    state = get_recording_input_state(recordings, recording.id)
    if state["active_confirmation"] != confirmation.to_dict():
        raise SharedReferenceError("SHARED_REFERENCE_REVISION_STALE", "录音参考已变化，请刷新。", status_code=409)
    state["confirmation"] = confirmation.to_dict()
    return state


def revoke_shared_reference(
    recordings,
    recording_id: str,
    *,
    confirmation_id: str | None = None,
) -> dict[str, Any]:
    recording = recordings.require_recording(recording_id)
    recordings._shared_reference_sessions.revoke(recording.id, confirmation_id=confirmation_id)
    recordings.invalidate_recording(recording.id)
    return assemble_input_state(recordings, recordings.require_recording(recording.id), preview=True)


def validate_recording_derived_montage(
    recordings,
    recording_id: str,
    formulas: Sequence[Mapping[str, Any]],
    *,
    bad_channels: Sequence[str] = (),
    confirmation_id: str | None = None,
) -> dict[str, Any]:
    recording = recordings.require_recording(recording_id)
    role_fp = role_fingerprint(recordings.storage_dir, recording)
    active = None
    if confirmation_id is not None:
        active = recordings._shared_reference_sessions.verify(
            recording, role_fingerprint=role_fp, confirmation_id=confirmation_id
        )
    columns, parsed_columns, display_labels, eeg_indices, evidence, _, _ = _evaluate_columns_and_reference(
        recordings, recording, user_declared_shared=(active is not None)
    )
    signals, source_mapping = validate_custom_derived_formulas(
        formulas,
        parsed_columns,
        display_labels,
        eeg_indices=eeg_indices,
        bad_channels=bad_channels,
        require_shared_reference=True,
        reference_evidence=evidence,
        source_columns=columns,
    )
    return {
        "valid": True,
        "reference_evidence": evidence.to_dict(),
        "source_mapping": source_mapping,
        "formulas": [
            {
                "name": s.name,
                "positive": s.positive,
                "negative_kind": s.kind,
                "negative_labels": list(s.negatives),
                **({"negative_weights": list(s.weights)} if s.weights else {}),
            }
            for s in signals
        ],
    }


def save_recording_presentation(
    recordings,
    recording_id: str,
    channels: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    recording = recordings.require_recording(recording_id)
    saved = save_channel_presentation(
        recordings.storage_dir,
        recording.id,
        recording.source_sha256,
        channels,
        channel_count=len(recording.raw_channel_labels or recording.channels),
    )
    return {"recording_id": recording.id, "channels": list(saved.values())}
