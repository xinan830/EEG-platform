"""Input aggregation and unchanged band formulas of individualized consumers."""
from dataclasses import replace

import numpy as np
import pytest

from app.algorithms.brainbeat.compute import compute_brainbeat
from app.algorithms.theta_beta.compute import compute_theta_beta
from app.algorithms.iapf.official import estimate_iapf
from app.algorithms.brainbeat.official import classic_brainbeat, segment_brainbeat
from app.scientific.primitives.spectral import band_power
from test_iapf_estimator import _spectrum

RANGE = {"start_s": 0., "end_s": 20.}


def test_brainbeat_fits_linear_mean_of_ordered_fz_pz_and_keeps_band_formula():
    fz = _spectrum(centers=(9.2,))
    pz = _spectrum(centers=(11.2,), heights=(.7,))
    pair = replace(fz, psd=np.concatenate([fz.psd, pz.psd * 3]))
    result = compute_brainbeat(pair, fz_channel="Fz-REF", pz_channel="Pz-AVG",
                              requested_range=RANGE, individualized=True)
    expected = estimate_iapf(replace(pair, psd=pair.psd.mean(axis=0, keepdims=True)))
    geometric = estimate_iapf(replace(pair, psd=np.exp(np.log(pair.psd).mean(axis=0, keepdims=True))))
    assert expected.value is not None and geometric.value is not None
    assert abs(expected.value - geometric.value) > .01
    assert result.value == pytest.approx(segment_brainbeat(pair.freqs, pair.psd[0], pair.psd[1], expected.value))
    evidence = result.evidence["extensions"]["iapf_evidence"]
    assert evidence["input_channels"] == ["Fz-REF", "Pz-AVG"]
    assert evidence["aggregation"] == "linear_psd_mean"
    assert evidence["model"]["scientific_version"] == "official-iapf-v7-specparam"


def test_theta_beta_individualized_uses_only_selected_channel_and_same_band_formula():
    source = _spectrum()
    expected = estimate_iapf(source)
    result = compute_theta_beta(source, channel="O1-REF", requested_range=RANGE,
                                frequency_mode="individualized")
    iaf = expected.value
    assert iaf is not None
    ratio = band_power(source.freqs, source.psd[0], iaf - 6, iaf - 4) / band_power(source.freqs, source.psd[0], iaf + 2, 30)
    assert result.value == pytest.approx(ratio)
    evidence = result.evidence["extensions"]["iapf_evidence"]
    assert evidence["input_channels"] == ["O1-REF"]
    assert evidence["aggregation"] == "single_channel"


def test_classic_and_standard_do_not_fit_iapf(monkeypatch):
    def forbidden(*_, **__):
        pytest.fail("non-individualized algorithm fitted IAPF")

    monkeypatch.setattr("app.algorithms.brainbeat.compute.estimate_iapf", forbidden)
    monkeypatch.setattr("app.algorithms.theta_beta.compute.estimate_iapf", forbidden)
    source = _spectrum()
    pair = replace(source, psd=np.concatenate([source.psd, source.psd * 2]))
    classic = compute_brainbeat(pair, fz_channel="Fz", pz_channel="Pz", requested_range=RANGE)
    standard = compute_theta_beta(source, channel="O1", requested_range=RANGE)
    assert classic.value == classic_brainbeat(pair.freqs, pair.psd[0], pair.psd[1])
    assert standard.value == band_power(source.freqs, source.psd[0], 4, 8) / band_power(source.freqs, source.psd[0], 13, 30)
    assert "iapf_evidence" not in classic.evidence["extensions"]
    assert "iapf_evidence" not in standard.evidence["extensions"]
