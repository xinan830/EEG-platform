"""Classify EDF/BDF channel headers before uploading signal samples."""

from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StrictBool, StringConstraints

from app.core.api_contract import error_response
from app.services.recordings.channel_settings import editable_recording, update_channels
from app.services.recordings.recording_import_errors import RecordingImportError

from app.scientific.contracts.signal_input_identity import parse_signal_label
from app.services.recordings.physiological_identity_sources import edf_import_channel_role, validated_import_identities_v2

router = APIRouter()


class ImportChannelHeader(BaseModel):
    label: Annotated[str, StringConstraints(max_length=16)]
    unit: Annotated[str, StringConstraints(max_length=8)]


class ImportChannelsRequest(BaseModel):
    channels: list[ImportChannelHeader] = Field(min_length=1, max_length=9999)


class ImportChannelSuggestion(BaseModel):
    label: str
    role: Literal["eeg", "ecg", "eog", "dedicated_eog", "emg", "stim", "auxiliary", "unconfirmed"]
    electrode: str | None
    positive_electrode: str | None
    negative_electrode: str | None
    mapping_label: str | None
    raw_montage_label: str
    shared_reference_montage_label: str | None
    is_bipolar: bool
    show_in_review: bool


@router.post("/import/channels")
def inspect_import_channels(payload: ImportChannelsRequest) -> list[ImportChannelSuggestion]:
    suggestions = []
    for channel in payload.channels:
        role = edf_import_channel_role(channel.label, "eeg", channel.unit)
        parsed = parse_signal_label(channel.label, native_type=role, unit=channel.unit)
        bipolar = role == "eeg" and parsed.structure == "bipolar"
        electrode = parsed.positive_electrode if role == "eeg" else None
        original_montage_label = parsed.raw_montage_label if role in {"eeg", "stim"} else "原始信号"
        shared_reference_label = None
        if bipolar:
            original_montage_label = f"{electrode}-{parsed.negative_electrode}"
            electrode = f"{electrode} / {parsed.negative_electrode}"
        elif electrode and parsed.structure == "unipolar" and parsed.reference_hint != "GND":
            original_montage_label = (
                f"{electrode}-{parsed.reference_token_raw}" if parsed.reference_token_raw else electrode
            )
            if parsed.reference_hint in {None, "REF"}:
                shared_reference_label = f"{electrode}-REF"
        suggestions.append(ImportChannelSuggestion(
            label=channel.label, role=role, electrode=None if bipolar else electrode, mapping_label=electrode,
            positive_electrode=parsed.positive_electrode if role == "eeg" else None,
            negative_electrode=parsed.negative_electrode if bipolar else None,
            raw_montage_label=original_montage_label, shared_reference_montage_label=shared_reference_label,
            is_bipolar=bipolar, show_in_review=role == "eeg",
        ))
    return suggestions


class ChannelSettingsUpdate(BaseModel):
    revision: int = Field(ge=0)
    source_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    declare_shared_reference: StrictBool
    rows: list[dict] = Field(min_length=1, max_length=9999)


@router.get("/{recording_id}/channel-settings")
def get_channel_settings(recording_id: str, request: Request):
    try:
        recording, snapshot, revision = editable_recording(request.app.state.recording_service, recording_id)
    except RecordingImportError as exc:
        return error_response(request, exc.status_code, exc.code, str(exc), exc.details)
    headers = [ImportChannelHeader(label=name, unit=unit) for name, unit in
               zip(recording.raw_channel_labels, recording.channel_units, strict=True)]
    suggestions = inspect_import_channels(ImportChannelsRequest(channels=headers))
    electrodes = {x["NativeChannelIndex"]: x["ElectrodeLabel"] for x in snapshot.get("Channels", [])}
    identities = {
        row["SourceColumn"]: row["identity"]
        for row in validated_import_identities_v2(snapshot, recording.raw_channel_labels, recording.channel_units)
    }
    conversion = snapshot.get("ConversionProvenance", {})
    device = conversion.get("source_columns", []) if conversion.get("source_format") == "wpf_raw" else []
    rows = []
    for i, suggestion in enumerate(suggestions):
        if device and str(device[i]["kind"]).casefold() in {"2", "bipolar"}:
            suggestion = suggestion.model_copy(update={"is_bipolar": True, "shared_reference_montage_label": None})
        role, name, visible = suggestion.role, suggestion.mapping_label, suggestion.show_in_review
        identity = identities.get(i)
        if "ImportReview" in snapshot:
            review = snapshot["ImportReview"][i]
            if identity is not None and role not in {"auxiliary", "stim"}:
                role = identity.primary_type
            name = electrodes.get(i, review["DisplayName"])
            visible = review["ShowInReview"]
        rows.append(dict(suggestion=suggestion, unit=headers[i].unit, role=role, name=name, visible=visible,
                         site=identity.site if identity else None,
                         use_as_eog_proxy=bool(identity and identity.is_eog_proxy)))
    return dict(revision=revision, source_sha256=recording.source_sha256, rows=rows,
                declare_shared_reference="ImportReferenceDeclaration" in snapshot)


@router.put("/{recording_id}/channel-settings")
def save_channel_settings(recording_id: str, payload: ChannelSettingsUpdate, request: Request):
    try:
        return update_channels(request.app.state.recording_service, recording_id, payload.revision,
                               payload.source_sha256, payload.rows, payload.declare_shared_reference)
    except RecordingImportError as exc:
        return error_response(request, exc.status_code, exc.code, str(exc), exc.details)
