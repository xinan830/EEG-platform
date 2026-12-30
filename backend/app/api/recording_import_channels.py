"""Classify EDF/BDF channel headers before uploading signal samples."""

from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints

from app.scientific.contracts.signal_input_identity import parse_signal_label
from app.services.recordings.physiological_identity_sources import edf_import_channel_role

router = APIRouter()


class ImportChannelHeader(BaseModel):
    label: Annotated[str, StringConstraints(max_length=16)]
    unit: Annotated[str, StringConstraints(max_length=8)]


class ImportChannelsRequest(BaseModel):
    channels: list[ImportChannelHeader] = Field(min_length=1, max_length=9999)


class ImportChannelSuggestion(BaseModel):
    label: str
    role: Literal["eeg", "ecg", "eog", "dedicated_eog", "emg", "auxiliary", "unconfirmed"]
    electrode: str | None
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
        original_montage_label = parsed.raw_montage_label if role == "eeg" else "原始信号"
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
            label=channel.label, role=role, electrode=electrode,
            raw_montage_label=original_montage_label, shared_reference_montage_label=shared_reference_label,
            is_bipolar=bipolar, show_in_review=role == "eeg",
        ))
    return suggestions
