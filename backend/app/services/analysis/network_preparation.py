"""Shared continuous network analysis filter and rejection contract."""

from app.models.analysis_config import OfflinePreprocessingRequest
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.scientific.primitives import BAND_RANGES_HZ, ConnectivityUnavailableError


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
