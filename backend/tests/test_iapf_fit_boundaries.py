"""Decision thresholds and per-window model ownership for the current IAPF."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from app.algorithms.iapf import official
from app.algorithms.iapf.runner import IapfAlgorithm
from app.algorithms.iapf.config import IapfConfig
from app.algorithm_runtime.contracts import AlgorithmInputs
from test_iapf_estimator import _spectrum


def _model(monkeypatch, *, r2=.8, mae=.2, height=.2, peaks=True):
    class Model:
        def __init__(self, **_):
            self.results = SimpleNamespace(
                get_params=lambda kind, **_: (np.array([[10.2, height, .8]]) if peaks else np.empty((0, 3)))
                if kind == "periodic" else np.array([-10., 1.5]),
                model=SimpleNamespace(get_component=lambda kind, **_: self.full if kind == "full" else self.background),
            )

        def fit(self, freqs, psd):
            self.full = np.log10(psd)
            self.background = -10 - 1.5 * np.log10(freqs)

        def get_metrics(self, kind, _):
            return r2 if kind == "gof" else mae

    monkeypatch.setattr(official, "SpectralModel", Model)


@pytest.mark.parametrize("r2,mae,height,source,reason", [
    (.8, .2, .2, "peak", None),
    (.800001, .199999, .200001, "peak", None),
    (.8, .2, .199999, "cog", None),
    (.799999, .2, .2, None, "model_r2_below_threshold"),
    (.8, .200001, .2, None, "model_mae_above_threshold"),
])
def test_exact_inclusive_model_thresholds(monkeypatch, r2, mae, height, source, reason):
    _model(monkeypatch, r2=r2, mae=mae, height=height)
    estimate = official.estimate_iapf(_spectrum())
    assert estimate.source == source
    assert estimate.gate_failed == reason


def test_absent_peak_and_zero_residual_are_unavailable(monkeypatch):
    _model(monkeypatch, peaks=False)
    estimate = official.estimate_iapf(_spectrum(centers=(), heights=(), sigmas=()))
    assert estimate.value is None
    assert estimate.gate_failed == "no_peak_no_cog"


@pytest.mark.parametrize("failure", ["missing", "fit", "interface"])
def test_dependency_and_fit_failures_keep_observed_curves(monkeypatch, failure):
    class BrokenModel:
        def __init__(self, **_):
            self.results = SimpleNamespace(get_params=lambda *_, **__: np.array([[10., np.nan, .8]]))

        def fit(self, *_):
            if failure == "fit":
                raise RuntimeError("fit failed")
            raise AttributeError("unsupported dependency interface")

    monkeypatch.setattr(official, "SpectralModel", None if failure == "missing" else BrokenModel)
    estimate = official.estimate_iapf(_spectrum(), include_diagnostics=True, channel="O1",
                                      requested_range={"start_s": 0, "end_s": 20})
    assert estimate.value is None
    assert estimate.gate_failed == ("specparam_dependency_unavailable" if failure == "missing" else "specparam_interface_unsupported" if failure == "interface" else "specparam_fit_failed")
    assert set(estimate.fit_diagnostics.arrays) == {"psd_v2_per_hz", "observed_log10_psd"}


def test_fit_is_once_per_static_dynamic_and_on_demand_window(monkeypatch):
    from app.algorithms.iapf import compute

    calls = []
    original = compute.estimate_iapf

    def counted(spectrum, **kwargs):
        calls.append(kwargs)
        return original(spectrum, **kwargs)

    monkeypatch.setattr(compute, "estimate_iapf", counted)
    source = _spectrum()
    recording = SimpleNamespace(load_spectrum=lambda **_: source)
    inputs = AlgorithmInputs(recording_id="r", channel="O1", sfreq_hz=250,
                             duration_s=24, payload=recording)
    algorithm = IapfAlgorithm()
    config = IapfConfig(channel="O1", mode="dynamic", start_s=0, end_s=24, window_s=20, step_s=2)
    dynamic = algorithm.execute_dynamic(inputs, config)
    assert dynamic.time_s == [20, 22, 24]
    assert len(calls) == 3
    assert all(item is not None for item in dynamic.fit_diagnostics)
    calls.clear()
    algorithm.execute_static(inputs, config.model_copy(update={"mode": "static"}))
    assert len(calls) == 1
    calls.clear()
    window = algorithm._execute_frame(inputs, config, 2, 22)
    assert len(calls) == 1
    assert window.evidence["extensions"]["iapf_fit"]["metadata"]["actual_range"] == {"start_s": 2, "end_s": 22}


def test_parallel_fits_are_isolated_and_evidence_settings_are_not_shared():
    def fit(center):
        return official.estimate_iapf(_spectrum(centers=(center,))).value

    centers = [9.2, 11.8, 9.2, 11.8]
    with ThreadPoolExecutor(max_workers=2) as pool:
        values = list(pool.map(fit, centers))
    np.testing.assert_allclose(values, centers, atol=.04)
    evidence = official.model_evidence()
    evidence["settings"]["peak_width_limits_hz"][0] = 99
    assert official.model_evidence()["settings"]["peak_width_limits_hz"] == [1., 8.]


def test_fit_requires_complete_declared_frequency_range():
    source = _spectrum()
    source = replace(source, freqs=source.freqs[:-5], psd=source.psd[:, :-5])
    estimate = official.estimate_iapf(source)
    assert estimate.value is None
    assert estimate.gate_failed == "insufficient_fit_bins"
