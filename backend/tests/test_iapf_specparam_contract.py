from __future__ import annotations

import numpy as np
from specparam import SpectralModel


def test_supported_specparam_public_api_recovers_analytic_fixed_gaussian_spectrum() -> None:
    freqs = np.arange(3.0, 30.0001, 0.1)
    expected_offset, expected_exponent = -10.0, 1.5
    expected_cf, expected_height, expected_sigma = 10.2, 0.5, 0.8
    aperiodic_log = expected_offset - expected_exponent * np.log10(freqs)
    peak_log = expected_height * np.exp(-0.5 * ((freqs - expected_cf) / expected_sigma) ** 2)
    power = np.power(10.0, aperiodic_log + peak_log)

    model = SpectralModel(
        aperiodic_mode="fixed", periodic_mode="gaussian",
        peak_width_limits=[1.0, 8.0], max_n_peaks=4, peak_threshold=1.5,
        verbose=False,
    )
    # The input vector is already cropped to the inclusive 3–30 Hz interval;
    # omitting freq_range keeps the last supplied bin in the returned curves.
    model.fit(freqs, power)

    peaks = np.asarray(model.results.get_params("periodic", version="fit"), dtype=float)
    offset, exponent = np.asarray(model.results.get_params("aperiodic", version="fit"), dtype=float)
    fitted_log = np.asarray(model.results.model.get_component("full", space="log"), dtype=float)
    background_log = np.asarray(model.results.model.get_component("aperiodic", space="log"), dtype=float)
    r2 = float(model.get_metrics("gof", "rsquared"))
    mae = float(model.get_metrics("error", "mae"))

    assert peaks.shape == (1, 3)
    np.testing.assert_allclose(peaks[0], [expected_cf, expected_height, expected_sigma], atol=0.02)
    np.testing.assert_allclose([offset, exponent], [expected_offset, expected_exponent], atol=0.02)
    assert not np.array_equal(fitted_log, background_log)
    assert fitted_log.shape == background_log.shape == freqs.shape
    assert np.isfinite(fitted_log).all() and np.isfinite(background_log).all()
    assert r2 >= 0.999
    assert mae <= 0.002
