"""Shared continuous network analysis filter and rejection contract."""

from app.models.analysis_config import OfflinePreprocessingRequest
from app.scientific.contracts.signal_input_identity import evaluate_reference_evidence, parse_signal_columns
from app.scientific.electrodes.common_reference import registered_spatial_sites
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.scientific.primitives import BAND_RANGES_HZ, ConnectivityUnavailableError


def network_provenance(recordings, recording, error_type=ConnectivityUnavailableError) -> dict:
    """Reject invalid groups before any cleaning, channel selection or cache lookup."""
    provenance = recordings.analysis_signal_provenance(recording)
    rows = provenance.get("formulas")
    if not rows and provenance.get("signal_mode") != "acquisition_montage" and not getattr(recording, "selected_montage_id", None):
        raw_labels = tuple(getattr(recording, "raw_channel_labels", ()) or getattr(recording, "channels", ()))
        raw_types = tuple(getattr(recording, "channel_types", ()))
        if len(raw_types) != len(raw_labels):
            raw_types = ("eeg",) * len(raw_labels)
        raw_units = tuple(getattr(recording, "channel_units", ()))
        if len(raw_units) != len(raw_labels):
            raw_units = ("uV",) * len(raw_labels)
        eeg_indices = [i for i, t in enumerate(raw_types) if str(t).casefold() == "eeg"]
        if len(eeg_indices) >= 2:
            labels = raw_labels
            if getattr(recording, "import_channel_column_mapping_json", None):
                from app.services.recordings.imported_analysis_signals import imported_source_channel_labels
                labels = imported_source_channel_labels(recording)
            parsed = parse_signal_columns(raw_labels, labels, raw_types, raw_units)
            evidence = evaluate_reference_evidence(parsed, eeg_column_indices=eeg_indices)
            if evidence.status == "conflict" or evidence.unavailable_reason in {
                "bipolar_source_columns_present",
                "mixed_bipolar_and_unipolar_sources",
                "ground_cannot_be_reference",
            }:
                raise error_type(
                    "NETWORK_REQUIRES_COMMON_REFERENCE",
                    f"网络分析拒绝原始双极或混合参考输入（{evidence.unavailable_reason}）。",
                )
        return provenance  # Native recording; no software montage to interpret.
    if not registered_spatial_sites(rows, recording.channels):
        raise error_type(
            "NETWORK_REQUIRES_COMMON_REFERENCE",
            "网络分析需要不同的物理正端和统一参考。请检查导联快照，不能混用硬件、平均或不同通道参考。",
        )
    return provenance


def network_spec(request) -> OfflinePreprocessingSpec:
    """Keep gaps isolated before filtering, with optional artifact decisions."""
    specs = (request.preprocessing or OfflinePreprocessingRequest()).to_specs()
    filters = ScientificFilterSpec(request.low_hz, request.high_hz, request.notch_hz,
                                   scope="contiguous_clean_segments")
    return OfflinePreprocessingSpec(filters, *specs)


def validate_connectivity_band(request) -> None:
    """Reject connectivity estimates outside the supplied passband in Hz."""
    low, high = BAND_RANGES_HZ[request.band]
    if request.low_hz > low or request.high_hz < high:
        raise ConnectivityUnavailableError(
            "FILTER_BAND_INCOMPATIBLE", f"预处理通带未覆盖目标频段 {low:g}–{high:g} Hz。")
