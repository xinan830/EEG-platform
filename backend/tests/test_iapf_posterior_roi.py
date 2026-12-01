"""Posterior ROI resolution, Scheme A time-domain virtual Oz, and end-to-end consumers."""

from __future__ import annotations

import numpy as np
import pytest

from app.algorithms.brainbeat.official import segment_brainbeat
from app.algorithms.iapf.posterior_roi import resolve_posterior_roi, synthesize_posterior_roi_signals
from app.models.run import RunCreateRequest, RunStatus
from app.scientific.primitives import DEFAULT_SPECTRAL_GATEWAY
from app.scientific.primitives.spectral import band_power
from app.services.analysis.results.iapf_fit import read_iapf_fit
from app.services.live_analysis.live_recording_access import LiveRecordingAccessSession, LiveSourceIdentity
from app.services.live_analysis.live_scalar_algorithms import LiveScalarAlgorithm
from app.services.recordings.sample_access_contract import SampleBlock
from on_demand_fixtures import configure_api


def test_resolve_posterior_roi_priorities_and_bipolar_rejection() -> None:
    plan_pz_oz = resolve_posterior_roi(["Fz", "Pz", "Oz", "O1", "O2"])
    assert plan_pz_oz.mode == "posterior_roi_pz_oz"
    assert plan_pz_oz.source_channels == ("Pz", "Oz")
    assert plan_pz_oz.virtual_oz_sources is None

    plan_virtual = resolve_posterior_roi(["Fz-REF", "Pz-REF", "O1-REF", "O2-REF"], preferred_channel="Fz-REF")
    assert plan_virtual.mode == "posterior_roi_pz_virtual_oz"
    assert plan_virtual.source_channels == ("Pz-REF", "O1-REF", "O2-REF")
    assert plan_virtual.virtual_oz_sources == ("O1-REF", "O2-REF")

    plan_bipolar_rejected = resolve_posterior_roi(["Fz", "Pz-Oz", "O1-O2"], preferred_channel="Fz")
    assert plan_bipolar_rejected.mode == "single_channel"
    assert plan_bipolar_rejected.source_channels == ("Fz",)

    assert resolve_posterior_roi(["Fz", "Oz"]).mode == "posterior_roi_oz_only"
    assert resolve_posterior_roi(["Fz", "O1", "O2"]).mode == "posterior_roi_virtual_oz_only"
    assert resolve_posterior_roi(["Fz", "Pz"]).mode == "posterior_roi_pz_only"


@pytest.mark.parametrize("algorithm_id,extra", [("iapf", {}), ("theta_beta", {"frequency_mode": "individualized"})])
def test_formula_rejected_channel_cannot_reenter_through_single_channel_fallback(algorithm_id, extra):
    from app.services.analysis.posterior_roi_source import _offline_role_matcher

    context = type("Ctx", (), {
        "_recordings": type("Recs", (), {
            "analysis_signal_provenance": staticmethod(lambda _: {"formulas": [
                {"name": "Pz-REF", "positive": "Cz", "negative_kind": "channel", "negative_labels": ["Pz"]},
            ]}),
        })(), "_recording": object(),
    })()
    with pytest.raises(ValueError, match="公式校验"):
        resolve_posterior_roi(["Pz-REF"], preferred_channel="Pz-REF", role_matcher=_offline_role_matcher(context))
    source = LiveRecordingAccessSession(
        LiveSourceIdentity("invalid-fallback", "stream", "schema"), 250., ("Cz", "Pz"), ("V", "V"), 10000,
    )
    source.set_montage({"DerivedChannels": [
        {"Name": "Pz-REF", "PositiveLabel": "Cz", "NegativeKind": 1, "NegativeLabels": ["Pz"], "DisplayOrder": 0},
    ]}, revision=1, effective_from_sample_counter=0)
    with pytest.raises(ValueError, match="公式校验"):
        LiveScalarAlgorithm(algorithm_id).configure(source, {"channels": ["Pz-REF"], **extra})


@pytest.mark.parametrize("reference,negatives", [(0, []), (2, ["M1", "M2"])])
def test_verified_single_channel_fallback_remains_available(reference, negatives):
    source = LiveRecordingAccessSession(
        LiveSourceIdentity("valid-fallback", "stream", "schema"), 250., ("Fz", "M1", "M2"), ("V",) * 3, 10000,
    )
    source.set_montage({"DerivedChannels": [
        {"Name": "Fz-REF", "PositiveLabel": "Fz", "NegativeKind": reference, "NegativeLabels": negatives, "DisplayOrder": 0},
    ]}, revision=1, effective_from_sample_counter=0)
    _, plan = LiveScalarAlgorithm("iapf").configure(source, {"channels": ["Fz-REF"]})
    assert plan.channels == ("Fz-REF",)


def test_live_missing_verified_roi_does_not_silently_choose_a_different_channel():
    source = LiveRecordingAccessSession(
        LiveSourceIdentity("missing-roi", "stream", "schema"), 250., ("Fz", "Pz", "Oz"), ("V",) * 3, 10000,
    )
    algorithm = LiveScalarAlgorithm("iapf")
    config, _ = algorithm.configure(source, {"channels": ["Fz"]})
    block = SampleBlock(source_identity=source.identity, start_sample=0, end_sample=7500,
                        sampling_rate_hz=250., channel_names=("Fz",), channel_units=("V",),
                        values_v=np.zeros((7500, 1)), unavailable_intervals=())
    result = algorithm.calculate("missing-roi", block, config, 0)
    assert result.value is None
    assert result.failure["code"] == "LIVE_SCALAR_WINDOW_UNAVAILABLE"


def test_scheme_a_time_domain_virtual_oz_cancels_antiphase_noise() -> None:
    sfreq = 200.0
    n_samples = int(20 * sfreq)
    t = np.arange(n_samples) / sfreq
    alpha = 18e-6 * np.sin(2.0 * np.pi * 10.5 * t)
    antiphase = 15e-6 * np.sin(2.0 * np.pi * 7.0 * t)
    pz = alpha * 0.9
    o1 = alpha + antiphase
    o2 = alpha - antiphase
    window_v = np.column_stack([pz, o1, o2])

    plan = resolve_posterior_roi(["Pz", "O1", "O2"])
    roi_signals = synthesize_posterior_roi_signals(window_v, ["Pz", "O1", "O2"], plan)
    assert roi_signals.shape == (n_samples, 2)
    np.testing.assert_allclose(roi_signals[:, 1], alpha, atol=1e-18)

    est = DEFAULT_SPECTRAL_GATEWAY.welch(roi_signals, sfreq, low_hz=1.0, high_hz=30.0)
    manual_oz = DEFAULT_SPECTRAL_GATEWAY.welch(
        (0.5 * (o1 + o2))[:, None], sfreq, low_hz=1.0, high_hz=30.0,
    )
    manual_pz = DEFAULT_SPECTRAL_GATEWAY.welch(pz[:, None], sfreq, low_hz=1.0, high_hz=30.0)
    np.testing.assert_allclose(est.psd[0], manual_pz.psd[0], rtol=1e-12, atol=1e-24)
    np.testing.assert_allclose(est.psd[1], manual_oz.psd[0], rtol=1e-12, atol=1e-24)
    # PSD-domain average of O1 and O2 retains the 7 Hz antiphase power, unlike time-domain Scheme A.
    o1_psd = DEFAULT_SPECTRAL_GATEWAY.welch(o1[:, None], sfreq, low_hz=1.0, high_hz=30.0).psd[0]
    o2_psd = DEFAULT_SPECTRAL_GATEWAY.welch(o2[:, None], sfreq, low_hz=1.0, high_hz=30.0).psd[0]
    assert np.max(np.abs(0.5 * (o1_psd + o2_psd) - manual_oz.psd[0])) > 1e-12


def test_iapf_and_individualized_consumers_use_posterior_roi_virtual_oz(tmp_path) -> None:
    _, recording, _, runs, _ = configure_api(
        tmp_path,
        duration_s=24.0,
        labels=["Fz", "Pz", "O1", "O2"],
        realistic_alpha=True,
    )
    iapf_run = runs.base.create(RunCreateRequest(
        recording_id=recording.id,
        analysis_type="official_algorithm",
        config={
            "algorithm_id": "iapf",
            "channel": "Fz-REF",
            "mode": "static",
            "time": {"start_s": 0.0, "end_s": 24.0},
        },
    ))
    assert iapf_run.status == RunStatus.COMPLETED, iapf_run.error
    iapf_val = iapf_run.result_summary["metric"]["output"]["value"]
    assert iapf_val is not None and 9.0 <= iapf_val <= 11.0
    roi_ev = iapf_run.result_summary["metric"]["official"]["iapf_evidence"]["posterior_roi"]
    assert roi_ev["roi_mode"] == "posterior_roi_pz_virtual_oz"
    assert roi_ev["virtual_oz_sources"] == ["O1-REF", "O2-REF"]

    service = type("Svc", (), {"runs": type("Runs", (), {
        "base": runs.base, "get": runs.get, "list_artifacts": runs.list_artifacts,
        "recordings": runs.recordings, "algorithm_runtime_registry": runs.algorithm_runtime_registry,
    })()})()
    fit = read_iapf_fit(service, iapf_run.run_id)
    assert fit.metadata is not None
    assert fit.metadata.roi_mode == "posterior_roi_pz_virtual_oz"
    assert fit.metadata.virtual_oz_sources == ["O1-REF", "O2-REF"]
    assert fit.metadata.roi_label

    bb_run = runs.base.create(RunCreateRequest(
        recording_id=recording.id,
        analysis_type="official_algorithm",
        config={
            "algorithm_id": "brainbeat_individualized",
            "channel": "Fz-REF",
            "secondary_channel": "Pz-REF",
            "mode": "static",
            "time": {"start_s": 0.0, "end_s": 24.0},
        },
    ))
    assert bb_run.status == RunStatus.COMPLETED, bb_run.error
    bb_iapf_ev = bb_run.result_summary["metric"]["official"]["iapf_evidence"]
    assert bb_iapf_ev["posterior_roi"]["roi_mode"] == "posterior_roi_pz_virtual_oz"
    assert bb_run.result_summary["metric"]["official"]["brainbeat_evidence"]["iapf_hz"] == pytest.approx(iapf_val)

    tb_run = runs.base.create(RunCreateRequest(
        recording_id=recording.id,
        analysis_type="official_algorithm",
        config={
            "algorithm_id": "theta_beta",
            "channel": "Fz-REF",
            "frequency_mode": "individualized",
            "mode": "static",
            "time": {"start_s": 0.0, "end_s": 24.0},
        },
    ))
    assert tb_run.status == RunStatus.COMPLETED, tb_run.error
    tb_iapf_ev = tb_run.result_summary["metric"]["official"]["iapf_evidence"]
    assert tb_iapf_ev["posterior_roi"]["roi_mode"] == "posterior_roi_pz_virtual_oz"
    assert tb_run.result_summary["metric"]["official"]["theta_beta_evidence"]["iapf_hz"] == pytest.approx(iapf_val)


def test_live_scalar_iapf_uses_posterior_roi_virtual_oz() -> None:
    sfreq = 250.0
    n_samples = int(20.0 * sfreq)
    rng = np.random.default_rng(7)
    freqs = np.fft.rfftfreq(n_samples, 1.0 / sfreq)
    log_power = -1.5 * np.log10(np.maximum(freqs, 1.0)) + 1.2 * np.exp(-0.5 * ((freqs - 10.2) / 0.7) ** 2)
    cols = []
    for _ in range(4):
        coeffs = np.sqrt(10.0 ** log_power) * np.exp(1j * rng.uniform(0.0, 2.0 * np.pi, len(freqs)))
        coeffs[0] = 0.0
        sig = np.fft.irfft(coeffs, n=n_samples)
        cols.append(sig / np.std(sig) * 25e-6)
    values = np.column_stack(cols)

    session = LiveRecordingAccessSession(
        LiveSourceIdentity("live-roi", "stream-1", "schema-1"),
        sfreq, ("Fz", "Pz", "O1", "O2"), ("V", "V", "V", "V"), int(40.0 * sfreq),
    )
    algo = LiveScalarAlgorithm("iapf")
    config, plan = algo.configure(session, {"channels": ["Fz"], "window_s": 20.0})
    assert config.channels == ["Fz"]
    assert plan.channels == ("Pz", "O1", "O2")

    block = SampleBlock(
        source_identity=LiveSourceIdentity("live-roi", "stream-1", "schema-1"),
        start_sample=0, end_sample=n_samples, sampling_rate_hz=sfreq,
        channel_names=plan.channels, channel_units=("V", "V", "V"), values_v=values[:, 1:],
        unavailable_intervals=(),
    )
    res = algo.calculate("live-roi", block, config, 0)
    assert res.state == "ready"
    assert res.value is not None and 9.0 <= res.value <= 11.5
    assert res.evidence["extensions"]["iapf_evidence"]["posterior_roi"]["roi_mode"] == "posterior_roi_pz_virtual_oz"


def test_pure_1f_spectrum_rejects_cog_and_blocks_individualized_consumers() -> None:
    from app.algorithms.brainbeat.compute import compute_brainbeat
    from app.algorithms.iapf.official import estimate_iapf
    from app.algorithms.theta_beta.compute import compute_theta_beta
    from app.scientific.primitives.spectral import SpectralEstimate

    freqs = np.arange(1.0, 30.0001, 0.25)
    pure_1f = (1e-10 / (freqs ** 1.4))[None, :]
    spec = SpectralEstimate(freqs, pure_1f, 1.0, 14, 14, None)
    est = estimate_iapf(spec, channel="Pz", requested_range={"start_s": 0.0, "end_s": 30.0})
    assert est.value is None
    assert est.source is None
    assert est.cog is None
    assert est.gate_failed == "no_peak_no_cog"

    tb = compute_theta_beta(spec, channel="Fz", requested_range={"start_s": 0.0, "end_s": 30.0},
                            frequency_mode="individualized", iapf_spectrum=spec)
    assert tb.value is None
    assert tb.quality == "unavailable"
    assert tb.failure is not None and tb.failure.code == "IAPF_UNAVAILABLE"

    pair = SpectralEstimate(freqs, np.vstack([pure_1f, pure_1f]), 1.0, 14, 14, None)
    bb = compute_brainbeat(pair, fz_channel="Fz", pz_channel="Pz",
                           requested_range={"start_s": 0.0, "end_s": 30.0},
                           individualized=True, iapf_spectrum=spec)
    assert bb.value is None
    assert bb.quality == "unavailable"
    assert bb.failure is not None and bb.failure.code == "IAPF_UNAVAILABLE"


def test_formula_aware_posterior_roi_rejects_misnamed_montage_channels() -> None:
    from app.services.analysis.posterior_roi_source import _offline_role_matcher

    # Offline formula check: Pz-REF actually computes Cz - Pz, while Oz-REF is valid Oz - REF.
    fake_context = type("Ctx", (), {
        "_recordings": type("Recs", (), {
            "analysis_signal_provenance": staticmethod(lambda _rec: {
                "formulas": [
                    {"name": "Pz-REF", "positive": "Cz", "negative_kind": "channel", "negative_labels": ["Pz"]},
                    {"name": "Oz-REF", "positive": "Oz", "negative_kind": "originalhardwarereference", "negative_labels": []},
                ]
            })
        })(),
        "_recording": object(),
    })()
    offline_plan = resolve_posterior_roi(
        ["Fz-REF", "Pz-REF", "Oz-REF"],
        preferred_channel="Fz-REF",
        role_matcher=_offline_role_matcher(fake_context),
    )
    assert offline_plan.mode == "posterior_roi_oz_only"
    assert offline_plan.source_channels == ("Oz-REF",)

    # Live montage check: Pz-REF actually computes Cz - Pz, while Oz-REF is valid Oz - REF.
    session = LiveRecordingAccessSession(
        LiveSourceIdentity("live-formula", "stream-1", "schema-1"),
        250.0, ("Fz", "Cz", "Pz", "Oz"), ("V", "V", "V", "V"), 10000,
    )
    session.set_montage({
        "DerivedChannels": [
            {"Name": "Fz-REF", "PositiveLabel": "Fz", "NegativeKind": 0, "NegativeLabels": [], "DisplayOrder": 0},
            {"Name": "Pz-REF", "PositiveLabel": "Cz", "NegativeKind": 1, "NegativeLabels": ["Pz"], "DisplayOrder": 1},
            {"Name": "Oz-REF", "PositiveLabel": "Oz", "NegativeKind": 0, "NegativeLabels": [], "DisplayOrder": 2},
        ]
    }, revision=1, effective_from_sample_counter=0)
    algo = LiveScalarAlgorithm("iapf")
    cfg, plan = algo.configure(session, {"channels": ["Fz-REF"]})
    assert cfg.window_s == 30.0
    assert cfg.step_s == 5.0
    assert plan.channels == ("Oz-REF",)


def test_live_iapf_isolates_unused_channel_nan_and_uses_30_5_defaults() -> None:
    sfreq = 250.0
    n_samples = int(30.0 * sfreq)
    rng = np.random.default_rng(11)
    freqs = np.fft.rfftfreq(n_samples, 1.0 / sfreq)
    log_power = -1.5 * np.log10(np.maximum(freqs, 1.0)) + 1.2 * np.exp(-0.5 * ((freqs - 10.2) / 0.7) ** 2)
    cols = []
    for _ in range(3):
        coeffs = np.sqrt(10.0 ** log_power) * np.exp(1j * rng.uniform(0.0, 2.0 * np.pi, len(freqs)))
        coeffs[0] = 0.0
        sig = np.fft.irfft(coeffs, n=n_samples)
        cols.append(sig / np.std(sig) * 25e-6)
    fz_nan = np.full(n_samples, np.nan, dtype=np.float64)
    values = np.column_stack([fz_nan, *cols])

    session = LiveRecordingAccessSession(
        LiveSourceIdentity("live-nan", "stream-1", "schema-1"),
        sfreq, ("Fz", "Pz", "O1", "O2"), ("V", "V", "V", "V"), int(40.0 * sfreq),
    )
    algo = LiveScalarAlgorithm("iapf")
    config, plan = algo.configure(session, {"channels": ["Fz"]})
    assert config.window_s == 30.0
    assert config.step_s == 5.0
    assert plan.channels == ("Pz", "O1", "O2")

    # Even if a block carrying Fz=NaN is passed, IAPF only checks/preprocesses Pz/O1/O2.
    block = SampleBlock(
        source_identity=LiveSourceIdentity("live-nan", "stream-1", "schema-1"),
        start_sample=0, end_sample=n_samples, sampling_rate_hz=sfreq,
        channel_names=("Fz", "Pz", "O1", "O2"), channel_units=("V", "V", "V", "V"),
        values_v=values, unavailable_intervals=(),
    )
    res = algo.calculate("live-nan", block, config, 0)
    assert res.state == "ready"
    assert res.value is not None and 9.0 <= res.value <= 11.5
