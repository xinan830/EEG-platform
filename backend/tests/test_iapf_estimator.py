from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from app.algorithms.iapf.official import estimate_iapf
from app.scientific.primitives.spectral import SpectralEstimate


def _spectrum(*, centers: tuple[float, ...] = (10.2,), heights: tuple[float, ...] = (0.5,),
              sigmas: tuple[float, ...] = (0.8,)) -> SpectralEstimate:
    freqs = np.arange(1.0, 30.0001, 0.25)
    log_psd = -10.0 - 1.5 * np.log10(freqs)
    for center, height, sigma in zip(centers, heights, sigmas, strict=True):
        log_psd += height * np.exp(-0.5 * ((freqs - center) / sigma) ** 2)
    return SpectralEstimate(freqs, np.power(10.0, log_psd)[None, :], 1.0, 9, 9, None)


def test_estimator_matches_independent_fixed_gaussian_reference_and_returns_curves() -> None:
    result = estimate_iapf(
        _spectrum(), channel="O1-REF", requested_range={"start_s": 30.0, "end_s": 50.0},
        actual_range={"start_s": 30.0, "end_s": 50.0}, include_diagnostics=True,
    )

    assert result.source == "peak"
    assert result.value == pytest.approx(10.2, abs=0.03)
    assert result.peak_height_log10 == pytest.approx(0.5, abs=0.03)
    assert result.peak_sigma_hz == pytest.approx(0.8, abs=0.05)
    assert result.model_r2 >= 0.999
    assert result.model_error <= 0.002
    diagnostic = result.fit_diagnostics
    assert diagnostic is not None
    assert diagnostic.metadata.channel == "O1-REF"
    assert diagnostic.metadata.requested_range == {"start_s": 30.0, "end_s": 50.0}
    assert diagnostic.axes["observed_frequency_hz"][0] == 1.0
    assert diagnostic.axes["fit_frequency_hz"][[0, -1]].tolist() == [3.0, 30.0]
    assert set(diagnostic.arrays) == {
        "psd_v2_per_hz", "observed_log10_psd", "aperiodic_fit_log10",
        "model_fit_log10", "flattened_log10_psd",
    }
    assert np.isfinite(np.concatenate(list(diagnostic.arrays.values()))).all()


@pytest.mark.parametrize("center", [7.0, 13.0])
def test_alpha_search_includes_both_endpoints(monkeypatch, center: float) -> None:
    class BoundaryModel:
        def __init__(self, **_):
            self.results = SimpleNamespace(
                get_params=lambda kind, version="fit": (np.array([[center, 0.6, 0.65]]) if kind == "periodic" else np.array([-10.0, 1.5])),
                model=SimpleNamespace(get_component=lambda name, space="log": self.full if name == "full" else self.aperiodic),
            )

        def fit(self, freqs, power):
            self.full = np.log10(power)
            self.aperiodic = -10.0 - 1.5 * np.log10(freqs)

        def get_metrics(self, category, measure):
            return 0.99 if category == "gof" else 0.01

    model = BoundaryModel()
    monkeypatch.setattr("app.algorithms.iapf.official.SpectralModel", lambda **_: model)
    result = estimate_iapf(_spectrum(centers=(center,), heights=(0.6,), sigmas=(0.65,)))
    assert result.source == "peak"
    assert result.value == pytest.approx(center, abs=0.08)


def test_two_alpha_peaks_choose_highest_gaussian_and_keep_both_candidates() -> None:
    result = estimate_iapf(
        _spectrum(centers=(9.2, 11.8), heights=(0.32, 0.58), sigmas=(0.55, 0.7)),
        channel="O1", requested_range={"start_s": 0.0, "end_s": 20.0}, include_diagnostics=True,
    )
    assert result.source == "peak"
    assert result.value == pytest.approx(11.8, abs=0.08)
    assert result.fit_diagnostics is not None
    candidates = result.fit_diagnostics.metadata.candidate_peaks
    assert len(candidates) == 2
    assert candidates[0].center_hz == pytest.approx(11.8, abs=0.08)


def test_weak_gaussian_uses_cog_and_is_labeled_as_fallback() -> None:
    result = estimate_iapf(
        _spectrum(heights=(0.15,)), channel="O1",
        requested_range={"start_s": 0.0, "end_s": 20.0}, include_diagnostics=True,
    )
    assert result.source == "cog"
    assert result.value == pytest.approx(10.2, abs=0.2)
    assert result.peak_quality == "good" or result.peak_quality == "weak"
    assert result.fit_diagnostics is not None
    assert result.fit_diagnostics.metadata.adopted_source == "cog"


def test_aperiodic_background_never_labels_numerical_cog_as_detected_peak() -> None:
    freqs = np.arange(1.0, 30.0001, 0.25)
    baseline = 1e-10 / freqs**1.2
    result = estimate_iapf(SpectralEstimate(freqs, baseline[None, :], 1.0, 9, 9, None))
    assert result.value is None
    assert result.source is None
    assert result.cog is None
    assert result.gate_failed == "no_peak_no_cog"
    assert result.peak_quality in {"weak", "unavailable"}


def test_invalid_psd_and_nonuniform_frequency_axis_are_explicitly_rejected() -> None:
    valid = _spectrum()
    negative = valid.psd.copy()
    negative[0, 20] = -1.0
    rejected = estimate_iapf(SpectralEstimate(valid.freqs, negative, 1.0, 9, 9, None))
    assert rejected.value is None
    assert rejected.gate_failed == "invalid_observed_psd"

    nonuniform = valid.freqs.copy()
    nonuniform[20:] += 0.01
    rejected = estimate_iapf(SpectralEstimate(nonuniform, valid.psd, 1.0, 9, 9, None))
    assert rejected.value is None
    assert rejected.gate_failed == "invalid_frequency_spacing"


@pytest.mark.parametrize(
    ("r2", "mae", "reason"),
    [(0.799999, 0.1, "model_r2_below_threshold"),
     (0.8, 0.200001, "model_mae_above_threshold")],
)
def test_fit_quality_gates_reject_scalar_but_keep_fitted_curves(monkeypatch, r2, mae, reason) -> None:
    class FakeModel:
        def __init__(self, **_):
            self.results = SimpleNamespace(
                get_params=lambda kind, version="fit": (np.array([[10.2, 0.5, 0.8]]) if kind == "periodic" else np.array([-10.0, 1.5])),
                model=SimpleNamespace(get_component=lambda name, space="log": self.log_psd),
            )

        def fit(self, freqs, power):
            self.log_psd = np.log10(power)

        def get_metrics(self, category, measure):
            return r2 if category == "gof" else mae

    monkeypatch.setattr("app.algorithms.iapf.official.SpectralModel", FakeModel)
    result = estimate_iapf(
        _spectrum(), channel="O1", requested_range={"start_s": 0.0, "end_s": 20.0},
        include_diagnostics=True,
    )
    assert result.value is None
    assert result.gate_failed == reason
    assert result.fit_diagnostics is not None
    assert result.fit_diagnostics.metadata.fit_status == "rejected"
    assert "model_fit_log10" in result.fit_diagnostics.arrays


def test_two_second_iapf_step_shares_eight_of_nine_welch_segments() -> None:
    from app.scientific.primitives.spectral import estimate_welch_psd

    sfreq = 250.0
    t = np.arange(int(22.0 * sfreq), dtype=np.float64) / sfreq
    signal = (15e-6 * np.sin(2 * np.pi * 9.5 * t)).reshape(-1, 1)
    win_a = estimate_welch_psd(signal[: int(20.0 * sfreq)], sfreq, low_hz=1.0, high_hz=30.0, include_segments=True)
    win_b = estimate_welch_psd(signal[int(2.0 * sfreq):], sfreq, low_hz=1.0, high_hz=30.0, include_segments=True)
    assert win_a.total_epochs == win_b.total_epochs == 9
    assert win_a.evidence["welch"]["overlap_fraction"] == 0.5
    assert win_a.evidence["welch"]["step_s"] == 2.0
    assert [round(x + 2.0, 6) for x in win_b.welch_segment_offsets_s[:-1]] == [
        round(x, 6) for x in win_a.welch_segment_offsets_s[1:]
    ]
