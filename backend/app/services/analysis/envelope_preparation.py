"""Shared CAP/HMM input selection, cache identity and envelope extraction."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from typing import Any

from app.services.analysis.cortical_inputs import select_cortical_channels
from app.models.envelope_cap import EnvelopeCapAnalyzeRequest
from app.models.gaussian_hmm import GaussianHmmAnalyzeRequest
from app.scientific.contracts.preprocessing import STANDARD_MONTAGE_NAME
from app.scientific.primitives import (
    EnvelopeCapUnavailableError,
    EnvelopeBinGridSpec,
    EnvelopeFeatureSet,
    TopomapGeometryContext,
    extract_band_envelope_bins,
    generate_envelope_bin_grid,
    prepare_envelope_topomap_geometry,
    validate_envelope_band_and_filter,
)
from app.services.analysis.envelope_execution import EnvelopeAnalysisExecutionControl
from app.services.analysis.network_preparation import network_provenance, network_spec
from app.services.preprocessing.analysis_preprocess_cache import PreprocessedRecording
from app.services.recordings.electrode_locations import recording_map_coordinates, resolve_montage_2d_coordinates
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
    scientific_channel_names,
)

try:
    IMPLEMENTATION_IDENTITY = f"brain-platform-backend-{version('brain-platform-backend')}"
except PackageNotFoundError:
    IMPLEMENTATION_IDENTITY = "brain-platform-backend-0.1.0"


EnvelopeRequest = EnvelopeCapAnalyzeRequest | GaussianHmmAnalyzeRequest


@dataclass(frozen=True)
class EnvelopeInput:
    prepared: PreprocessedRecording
    source_sha256: str | None
    source_id: str
    montage_name: str
    effective_ref: str
    roles_sig: str
    geometry: dict[str, Any] | None
    indices: list[int]
    channels: list[str]
    labels: dict[str, str]
    excluded: list[str]
    reject_active: bool
    cleaning_active: bool

    def cache_key(self, algorithm: str, recording_id: str, request: EnvelopeRequest) -> str:
        payload = {
            "algo": algorithm, "impl": IMPLEMENTATION_IDENTITY,
            "rec": recording_id, "src": self.source_id, "roles": self.roles_sig,
            "montage": self.montage_name, "ref": self.effective_ref,
            "channels": self.channels, "labels": self.labels, "excluded": self.excluded,
            "electrode_geometry": self.geometry, "req": request.model_dump(mode="json"),
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]


def prepare_envelope_input(
    recordings: Any, offline_preprocessing: Any, recording_id: str,
    request: EnvelopeRequest, control: EnvelopeAnalysisExecutionControl,
) -> EnvelopeInput:
    """Select the requested montage and prepare continuous volts in original sample order."""
    recording = recordings.require_recording(recording_id)
    target_recording = (
        recordings.select_analysis_montage(recording, request.montage_id)
        if request.montage_id
        else recording
    )

    est_sfreq = getattr(target_recording, "sfreq", None)
    if est_sfreq is not None and float(est_sfreq) > 0.0:
        sfreq_val = float(est_sfreq)
        validate_envelope_band_and_filter(request.band, sfreq_val, request.low_hz, request.high_hz)
        est_samples = getattr(target_recording, "sample_count", None)
        if est_samples is None and getattr(target_recording, "duration_s", None) is not None:
            est_samples = int(round(float(target_recording.duration_s) * sfreq_val))
        if est_samples is not None and int(est_samples) > 0:
            generate_envelope_bin_grid(
                start_s=request.start_s,
                end_s=request.end_s,
                total_samples=int(est_samples),
                sfreq_hz=sfreq_val,
                envelope_bin_ms=request.envelope_bin_ms,
            )

    provenance_info = network_provenance(recordings, target_recording, EnvelopeCapUnavailableError)
    prep_spec = network_spec(request)
    bad_spec = prep_spec.bad_channels
    art_spec = prep_spec.artifact_rejection
    rem_spec = prep_spec.artifact_removal
    with control.batch_chunk_lease():
        prepared = offline_preprocessing.prepare_continuous(
            target_recording,
            preprocessing_spec=prep_spec,
            execution_context=control,
            low_hz=request.low_hz,
            high_hz=request.high_hz,
            notch_hz=request.notch_hz,
            bad_channel_spec=bad_spec if (bad_spec and bad_spec.is_active) else None,
            artifact_rejection_spec=art_spec if (art_spec and art_spec.is_active) else None,
            artifact_removal_spec=rem_spec if (rem_spec and rem_spec.is_active) else None,
        )
    control.check_cancelled()

    scientific = {name.casefold() for name in scientific_channel_names(recordings, target_recording)}
    storage_dir = getattr(recordings, "storage_dir", None)
    roles = (
        resolve_recording_roles(storage_dir, target_recording)
        if (storage_dir is not None and hasattr(target_recording, "extension"))
        else ()
    )
    roles_sig = str(role_fingerprint(storage_dir, target_recording) or "") if roles else ""
    selection = select_cortical_channels(
        prepared.channel_names, scientific, provenance_info,
        (r.name for r in roles if not r.identity.is_eeg_primary),
        require_single=True, check_cancelled=control.check_cancelled,
    )
    cortical_indices, cortical_channels = selection.indices, selection.channels
    excluded_non_cortical = selection.excluded
    channel_labels = selection.labels

    montage_name = str(provenance_info.get("montage_name") or "")
    effective_ref = str(provenance_info.get("analysis_reference") or "")
    geometry = provenance_info.get("electrode_geometry")
    source_id = str(
        getattr(getattr(prepared, "contract", None), "identity", None)
        or getattr(prepared, "source_identity", "")
        or ""
    )
    source_sha256 = getattr(target_recording, "source_sha256", None)
    return EnvelopeInput(
        prepared=prepared, source_sha256=source_sha256, source_id=source_id or source_sha256 or "",
        montage_name=montage_name, effective_ref=effective_ref, roles_sig=roles_sig, geometry=geometry,
        indices=cortical_indices, channels=cortical_channels, labels=channel_labels,
        excluded=excluded_non_cortical, reject_active=art_spec.policy == "reject",
        cleaning_active=any(spec.is_active for spec in (bad_spec, art_spec, rem_spec)),
    )


def extract_envelope_input(
    inputs: EnvelopeInput, request: EnvelopeRequest, control: EnvelopeAnalysisExecutionControl,
) -> tuple[EnvelopeBinGridSpec, EnvelopeFeatureSet, TopomapGeometryContext]:
    """Extract only on cache miss. Interval indices stay absolute across the sliced view."""
    prepared = inputs.prepared
    cortical_channels = inputs.channels
    channel_labels = inputs.labels
    geometry = inputs.geometry
    sfreq = float(prepared.sfreq)
    total_samples = int(prepared.data.shape[0])
    validate_envelope_band_and_filter(request.band, sfreq, request.low_hz, request.high_hz)
    grid = generate_envelope_bin_grid(
        start_s=request.start_s,
        end_s=request.end_s,
        total_samples=total_samples,
        sfreq_hz=sfreq,
        envelope_bin_ms=request.envelope_bin_ms,
    )

    selected_set = {c.casefold() for c in cortical_channels}
    rejected_samples: list[tuple[int, int]] = []
    channel_rejected_samples: dict[str, list[tuple[int, int]]] = {}
    if inputs.reject_active:
        for seg in getattr(prepared, "artifact_intervals", ()) or ():
            seg_chs = {str(c).casefold() for c in (getattr(seg, "channels", ()) or ())}
            if seg_chs and not (seg_chs & selected_set):
                continue
            s = max(0, int(seg.start_sample))
            e = min(total_samples, int(seg.end_sample))
            if e > s:
                if not seg_chs:
                    rejected_samples.append((s, e))
                else:
                    for ch in seg_chs & selected_set:
                        channel_rejected_samples.setdefault(ch, []).append((s, e))

    interval_view = prepared.data[grid.start_sample:grid.end_sample]
    feature_set = extract_band_envelope_bins(
        interval_view,
        sfreq,
        cortical_channels,
        grid,
        band=request.band,
        prep_low_hz=request.low_hz,
        prep_high_hz=request.high_hz,
        bad_intervals_samples=rejected_samples,
        channel_bad_intervals_samples=channel_rejected_samples,
        data_offset_sample=grid.start_sample,
        channel_indices=inputs.indices,
        check_cancelled=control.check_cancelled,
        batch_chunk_lease=control.batch_chunk_lease,
    )

    with control.batch_chunk_lease():
        map_positions: dict[str, object] = {}
        if geometry:
            projected = recording_map_coordinates(geometry, list(channel_labels.values()))
            map_positions = {lbl: {"status": "available", "x": xy[0], "y": xy[1]} for lbl, xy in projected.items()}
        topomap_geom = prepare_envelope_topomap_geometry(
            cortical_channels,
            channel_labels,
            map_positions,
            lambda: {} if geometry else resolve_montage_2d_coordinates(STANDARD_MONTAGE_NAME),
        )

    return grid, feature_set, topomap_geom
