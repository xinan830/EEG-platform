"""Regression at the HTTP model and the actual recording sample boundaries."""

import pytest
from pydantic import ValidationError

from app.core.recording_time import analysis_samples
from app.models.source_localization import SourceLocalizationRequest
from app.scientific.primitives import generate_envelope_bin_grid, generate_sample_grid
from app.services.analysis.source_localization_sampling import validate_and_slice_window


def test_source_limit_is_independent_of_start_offset():
    args = dict(start_s=4.001, montage_id="test", selected_reference="REF",
                channel_names=[f"E{i}" for i in range(19)])
    request = SourceLocalizationRequest(end_s=64.001, **args)
    assert validate_and_slice_window(64001, 1000, request.start_s, request.end_s)[:2] == (4001, 64001)
    with pytest.raises(ValidationError, match="60"):
        SourceLocalizationRequest(end_s=64.002, **args)


@pytest.mark.parametrize("builder,options", [
    (generate_envelope_bin_grid, dict(envelope_bin_ms=100)),
    (generate_sample_grid, dict(window_s=10, step_s=5)),
])
def test_complete_segments_never_change_the_outer_request(builder, options):
    kwargs = dict(start_s=32.001, sfreq_hz=1000, total_samples=73001, **options)
    grid = builder(end_s=73.001, **kwargs)
    assert (grid.start_sample, grid.end_sample) == (32001, 73001)
    assert builder(end_s=None, **kwargs) == grid
    with pytest.raises(ValueError, match="超出"):
        builder(end_s=73.002, **kwargs)


@pytest.mark.parametrize("rate", [200, 250, 256, 300, 500, 1000, 2048])
def test_all_review_wire_forms_preserve_identical_bounds(rate):
    first = 32 * rate + 1
    stop = first + 30 * rate + 3
    start, end = first / rate, stop / rate
    span = (stop - first) / rate
    assert analysis_samples(start, rate, stop, window_s=span) == (first, stop)
    assert analysis_samples(start, rate, stop, end_s=end) == (first, stop)
    assert validate_and_slice_window(stop, rate, start, end)[:2] == (first, stop)
    with pytest.raises(ValueError, match="超出"):
        analysis_samples(start, rate, stop - 1, window_s=span)
