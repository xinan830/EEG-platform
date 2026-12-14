"""Boundary regressions for specparam-decompose-v3.1."""
from types import SimpleNamespace
import json

import numpy as np
import pytest
from pydantic import ValidationError

from app.models.specparam_panel import SpecparamAnalyzeRequest
from app.scientific.primitives import specparam_peak_validation as validation
from app.scientific.primitives.specparam_decompose import SpecparamUnavailableError, compute_specparam_decomposition
from app.scientific.primitives.specparam_topomap import build_exponent_topomap
from app.services.recordings.physiological_identity_sources import resolve_edf_roles
from tests.test_specparam_panel import _synthesize_aperiodic_plus_oscillations as synth, _synthesize_knee_signal


def test_only_accepted_welch_samples_contribute_duration():
    samples = synth(duration_s=40, n_channels=1)
    gaps = [(i, i+1) for i in range(800, 8000, 600)]
    result = compute_specparam_decomposition(samples, 200, ('Cz',), bad_intervals_samples=gaps)
    assert result.clean_segment_count == 1
    assert result.effective_duration_s == 4
    assert result.channels[0].signal_quality == 'insufficient_data'
    assert result.channels[0].exponent_ci_low is None
    assert compute_specparam_decomposition(samples[:1599], 200, ('Cz',)).effective_duration_s == 6
    with pytest.raises(SpecparamUnavailableError, match='4'):
        compute_specparam_decomposition(samples[:799], 200, ('Cz',))


def test_knee_jackknife_uses_knee_model_and_fails_closed(monkeypatch):
    samples = _synthesize_knee_signal(n_channels=1)
    original = validation.SpectralModel
    modes = []

    def observe(**kwargs):
        modes.append(kwargs['aperiodic_mode'])
        return original(**kwargs)

    monkeypatch.setattr(validation, 'SpectralModel', observe)
    ch = compute_specparam_decomposition(samples, 200, ('Cz',), aperiodic_mode='knee').channels[0]
    assert len(modes) >= 8 and set(modes) == {'knee'}
    assert ch.exponent_ci_low < ch.exponent < ch.exponent_ci_high
    assert (ch.exponent_ci_low + ch.exponent_ci_high) / 2 == pytest.approx(ch.exponent)
    assert ch.exponent == pytest.approx(2, abs=0.25)

    def fail(**kwargs):
        raise RuntimeError('replicate failed')

    monkeypatch.setattr(validation, 'SpectralModel', fail)
    ch = compute_specparam_decomposition(samples, 200, ('Cz',)).channels[0]
    assert ch.success and ch.exponent_ci_low is ch.exponent_ci_high is None
    assert ch.aperiodic_quality == 'low_confidence'
    assert 'exponent_ci_unavailable' in ch.quality_flags


def test_one_transient_detection_cannot_validate_two_nearby_peaks():
    peaks = np.array([[10., .65, 1.], [11., .3, 1.]])
    matched = validation.assign_block_peaks(peaks, [[10.25], [], []])
    assert matched == [[[10.25], [], []], [[], [], []]]
    result = validation.validate_candidate_peak(original_log10=np.zeros(10), modeled_log10=np.zeros(10),
        center_freq_hz=10, power_log10=.65, bandwidth_hz=2, peak_width_min_hz=1, peak_width_max_hz=8,
        effective_duration_s=30, signal_quality='valid', detected_cfs_per_block=matched[0])
    assert result['quality_status'] == 'transient'
    assert result['center_frequency_std_hz'] is None
    assert result['peak_presence_ratio'] == .333


def test_flat_channel_invalid_and_does_not_remove_valid_channel():
    data = synth(n_channels=2)
    data[:, 0] = 0
    flat, good = compute_specparam_decomposition(data, 200, ('Fz', 'Cz')).channels
    assert not flat.success and flat.exponent is None
    assert {flat.quality_status, flat.signal_quality, flat.aperiodic_quality,
            flat.periodic_quality, flat.model_quality} == {'invalid'}
    assert good.success and good.reliable_peak_count >= 2


@pytest.mark.parametrize('bounds', [{'freq_min_hz': 1.0}, {'freq_max_hz': 46.0}, {'notch_hz': np.inf}])
def test_invalid_filter_or_nonfinite_parameter_rejected(bounds):
    with pytest.raises(ValidationError):
        SpecparamAnalyzeRequest(**bounds)


_SITES = {'F3': (-.6, -.6), 'F4': (.6, -.6), 'O1': (-.6, .6), 'O2': (.6, .6)}


def _map(sites, positions=None, **overrides):
    channels = [SimpleNamespace(**dict(dict(channel=name, signal_quality='valid', aperiodic_quality='valid',
                    success=True, exponent=1.4), **(overrides if i == 0 else {}))) for i, name in enumerate(sites)]
    return build_exponent_topomap(channels, {name: name for name in sites}, positions or {}, lambda: sites)


@pytest.mark.parametrize('sites', [
    {'Fp1': (-.3, -.8), 'Fp2': (.3, -.8), 'F3': (-.5, -.4), 'F4': (.5, -.4)},
    {'T7': (-.9, 0), 'F7': (-.6, -.6), 'P7': (-.6, .4), 'O1': (-.25, .85)},
    {str(x): (x, x) for x in (-.6, -.2, .2, .6)},
    {**_SITES, 'duplicate': _SITES['F4']},
])
def test_spatially_unsupported_maps_are_unavailable(sites):
    result = _map(sites)
    assert not result['available'] and result['unavailable_reason'] and result['grid_values'] == []


@pytest.mark.parametrize('position', [None, {}, {'status': 'available', 'x': -.6, 'y': -.6, 'enabled': False},
                                      {'status': 'available', 'x': np.nan, 'y': -.6}])
def test_explicit_invalid_coordinates_never_fall_back_to_template(position):
    assert not _map(_SITES, {'F3': position})['available']


def test_coverage_counts_rendered_grid_and_excludes_poor_signal():
    assert not _map(_SITES, signal_quality='low_confidence', quality_flags=['short_window','high_bad_sample_ratio'])['available']
    assert not _map(_SITES, aperiodic_quality='invalid')['available']
    assert not _map(_SITES, success=False)['available']
    result = _map(_SITES)
    assert result['available']
    axis = np.linspace(-1, 1, result['grid_width'])
    inside = np.hypot(axis[:, None], axis[None, :]) <= 1
    valid = sum(v is not None for row in result['grid_values'] for v in row)
    assert result['grid_values'][32][32] is None  # inside hull, too far from any electrode
    assert result['spatial_coverage_ratio'] == pytest.approx(valid / inside.sum())


def test_geometry_binds_only_verified_electrodes():
    labels = ['CH0001', 'CH0002', 'AUX1', 'GND']
    aliases = ['X1', 'X2', 'Fz', 'Cz']
    snapshot = {'Channels': [{'NativeChannelIndex': i, 'ElectrodeLabel': label, 'ExpectedKind': 1}
                             for i, label in enumerate(aliases)],
                'ElectrodeGeometry': {'electrodes': [{'native_channel_index': 0, 'label': 'X1'}]}}
    mapping = [{'native_channel_index': i, 'source_column': i} for i in range(4)]
    recording = SimpleNamespace(raw_channel_labels=labels, channel_units=['V']*4, channel_types=['eeg']*4,
                    import_channel_configuration_snapshot_json=json.dumps(snapshot),
                    import_channel_column_mapping_json=json.dumps(mapping))
    assert [r.identity.primary_type for r in resolve_edf_roles(recording, {})] == ['eeg'] + ['unconfirmed']*3
