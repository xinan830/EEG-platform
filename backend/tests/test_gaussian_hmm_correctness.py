"""Root regressions for convergence, actual emissions, label identity and admission."""

from concurrent.futures import CancelledError, ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
import time

from hmmlearn.base import ConvergenceMonitor
from hmmlearn.hmm import GaussianHMM
import numpy as np
import pytest

import app.scientific.primitives.gaussian_hmm as hmm
import app.scientific.primitives.gaussian_hmm_fitting as fitting
from app.scientific.primitives.envelope_features import EnvelopeBinRecord, EnvelopeFeatureSet
from app.services.analysis.envelope_execution import EnvelopeAnalysisExecutionControl
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator


def _features():
    raw = np.asarray([[1., 5., 2.], [5., 1., 2.]] * 60)
    bins = [EnvelopeBinRecord(i, i * 20, (i + 1) * 20, i * .1, (i + 1) * .1,
            (i + .5) * .1, True, None, 1.) for i in range(len(raw))]
    return EnvelopeFeatureSet(("F3", "F4", "Cz"), bins, raw, ((0, len(raw)),), 0, 0.)


def _model(covariance="diag", *, flip=False, empty=False):
    model = GaussianHMM(n_components=2, covariance_type=covariance)
    model.n_features = 2
    model.means_ = np.asarray([[-.25, .5], [.75, -.5]])
    model.startprob_ = np.asarray([.6, .4])
    model.transmat_ = np.asarray([[.8, .2], [.3, .7]])
    if covariance == "diag":
        model.covars_ = np.asarray([[.4, .7], [.8, .6]])
    elif covariance == "spherical":
        # Actual fitted hmmlearn 0.3.3 stores each scalar repeated D times.
        model._covars_ = np.asarray([[.4, .4], [.8, .8]])
    else:
        model.covars_ = np.asarray([[[.4, .1], [.1, .7]], [[.8, -.2], [-.2, .6]]])
    model.monitor_ = SimpleNamespace(iter=12)
    labels = np.zeros(120, dtype=int) if empty else np.arange(120) % 2
    post = np.eye(2)[labels] * .8 + .1
    if flip:
        model.means_ = model.means_[::-1].copy()
        model._covars_ = model._covars_[::-1].copy()
        model.startprob_ = model.startprob_[::-1].copy()
        model.transmat_ = model.transmat_[::-1, ::-1].copy()
        labels = 1 - labels
        post = post[:, ::-1]
    model.predict = lambda *a, **k: labels.copy()
    model.predict_proba = lambda *a, **k: post.copy()
    return model


@pytest.mark.parametrize("history,accepted", [
    ([-100., -99.], False), ([-100., -101.], False),
    ([-100., -99.999999], True), ([-100., -100.000000001], True),
    ([-100., float("nan")], False),
])
def test_actual_convergence_gate_distinguishes_final_iteration_plateau_from_budget(history, accepted):
    model = _model()
    model.monitor_ = ConvergenceMonitor(tol=1e-4, n_iter=2, verbose=False)
    for value in history:
        model.monitor_.report(value)
    assert model.monitor_.converged  # Includes the upstream iteration-budget condition.
    model.score = lambda *a, **k: history[-1]
    actual = fitting._validate_converged_hmm(model, np.ones((120, 2)), [120])
    assert (actual is not None) == accepted


def test_nonfinite_em_step_aborts_only_that_restart(monkeypatch):
    def invalid_fit(model, x, lengths):
        model.monitor_.report(float("nan"))
        pytest.fail("Non-finite restart continued")

    monkeypatch.setattr(fitting.GaussianHMM, "fit", invalid_fit)
    assert fitting._fit_single_hmm(
        np.ones((100, 2)), [100], k=2, covariance_type="diag",
        n_iter=500, tol=1e-4, min_covar=.001, seed=17,
    ) is None


def test_real_nonconverged_fit_is_rejected_and_em_cancellation_is_not_swallowed(monkeypatch):
    x = np.random.default_rng(0).normal(size=(500, 3)) + 5.
    kwargs = dict(k=3, covariance_type="diag", n_iter=50, tol=1e-10, min_covar=.001, seed=17)
    assert fitting._fit_single_hmm(x, [500], **kwargs) is None
    cancelled = Event()
    original_report = ConvergenceMonitor.report

    def report(monitor, value):
        original_report(monitor, value)
        cancelled.set()

    def check():
        if cancelled.is_set():
            raise CancelledError()

    monkeypatch.setattr(ConvergenceMonitor, "report", report)
    with pytest.raises(CancelledError):
        fitting._fit_single_hmm(x, [500], **kwargs, check_cancelled=check)


@pytest.mark.parametrize("mode", ["channel_zscore", "raw_uv"])
@pytest.mark.parametrize("covariance", ["diag", "spherical", "full"])
def test_output_emissions_are_model_parameters_in_physical_and_z_units(monkeypatch, mode, covariance):
    model = _model(covariance)
    monkeypatch.setattr(hmm, "_fit_single_hmm", lambda *a, **kw: (model, -100.))
    result = hmm.fit_gaussian_hmm(_features(), state_count=2, standardize_mode=mode,
        covariance_type=covariance, restart_count=1, compute_candidate_k=False)
    assert result.mean_ari is None and result.min_ari is None
    assert result.ari_values == result.stability_seeds == []
    expected_mean = model.means_ * 2 + 3 if mode == "channel_zscore" else model.means_
    expected_var = np.diagonal(fitting.emission_covariances(model), axis1=1, axis2=2)
    if mode == "channel_zscore":
        expected_var = expected_var * 4
    for i, state in enumerate(result.states):
        np.testing.assert_allclose(state.emission_mean_uv[:2], expected_mean[i], atol=1e-14)
        np.testing.assert_allclose(state.emission_var_uv2[:2], expected_var[i], atol=1e-14)
        np.testing.assert_allclose(state.emission_mean_z[:2], (expected_mean[i] - 3) / 2, atol=1e-14)
        assert state.emission_mean_uv[2] is None
        assert state.emission_mean_z[2] is None
        assert state.emission_var_uv2[2] is None
    assert result.channel_scaling["means_uv"] == [3., 3., 2.]
    assert result.channel_scaling["stds_uv"] == [2., 2., 0.]


def test_equal_occupancy_amplitude_raw_ids_do_not_change_outputs_and_empty_states_keep_emissions(monkeypatch):
    def run(model):
        monkeypatch.setattr(hmm, "_fit_single_hmm", lambda *a, **kw: (model, -100.))
        return hmm.fit_gaussian_hmm(_features(), state_count=2, restart_count=1, compute_candidate_k=False)
    first, flipped = run(_model()), run(_model(flip=True))
    assert first.states == flipped.states
    assert first.state_labels_per_bin == flipped.state_labels_per_bin
    assert first.posterior_per_bin == flipped.posterior_per_bin
    assert first.learned_transitions == flipped.learned_transitions
    assert first.empirical_transitions == flipped.empirical_transitions
    empty = run(_model(empty=True)).states[1]
    assert empty.bin_count == 0
    assert empty.emission_mean_uv[:2] == [4.5, 2.]
    assert empty.emission_var_uv2[:2] == [3.2, 2.4]


def test_cancel_after_last_fit_releases_admission_before_decode(monkeypatch):
    cancelled = Event()
    coord = ScientificComputeCoordinator(max_active=1)
    def check():
        if cancelled.is_set():
            raise CancelledError()
    def fit(*a, **kw):
        assert coord.snapshot()["active"] == 1
        cancelled.set()
        return _model(), -100.
    monkeypatch.setattr(hmm, "_fit_single_hmm", fit)
    control = EnvelopeAnalysisExecutionControl(check, compute_coordinator=coord)
    with pytest.raises(CancelledError):
        hmm.fit_gaussian_hmm(_features(), state_count=2, restart_count=1, compute_candidate_k=False,
            check_cancelled=check, batch_chunk_lease=control.batch_chunk_lease)
    assert coord.snapshot()["active"] == 0


def test_waiting_interactive_work_runs_between_fit_and_decode(monkeypatch):
    coord = ScientificComputeCoordinator(max_active=1)
    control = EnvelopeAnalysisExecutionControl(lambda: None, compute_coordinator=coord)
    admitted = Event()
    order = []
    model = _model()
    predict = model.predict
    def decode(*a, **kw):
        assert admitted.is_set()
        order.append("decode")
        return predict(*a, **kw)
    model.predict = decode
    def interactive():
        with coord.acquire("interactive"):
            order.append("interactive")
            admitted.set()
    with ThreadPoolExecutor(max_workers=1) as pool:
        futures = []
        def fit(*a, **kw):
            order.append("fit")
            futures.append(pool.submit(interactive))
            deadline = time.monotonic() + 3.
            while coord.snapshot()["waiting"]["interactive"] == 0:
                assert time.monotonic() < deadline
                time.sleep(.001)
            return model, -100.
        monkeypatch.setattr(hmm, "_fit_single_hmm", fit)
        hmm.fit_gaussian_hmm(_features(), state_count=2, restart_count=1, compute_candidate_k=False,
            batch_chunk_lease=control.batch_chunk_lease)
        futures[0].result(timeout=3)
    assert order == ["fit", "interactive", "decode"]
    assert coord.snapshot()["active"] == 0


@pytest.mark.parametrize("covariance", ["diag", "spherical", "full"])
def test_real_gaussian_markov_recovery_reports_emissions_and_resets_gap(covariance):
    rng = np.random.default_rng(19)
    truth = np.zeros(800, dtype=int)
    for i in range(1, len(truth)):
        truth[i] = truth[i - 1] ^ int(rng.random() < .06)
    centers = np.asarray([[4., 8.], [8., 4.]])
    raw = centers[truth] + rng.normal(scale=.35, size=(800, 2))
    raw = np.column_stack((raw, np.full(800, 2.)))
    bins = [EnvelopeBinRecord(i, i * 20, (i + 1) * 20, i * .1, (i + 1) * .1,
        (i + .5) * .1, i != 400, "REJECTED" if i == 400 else None, 1.) for i in range(800)]
    features = EnvelopeFeatureSet(("F3", "F4", "Cz"), bins, raw, ((0, 400), (401, 800)), 0, 0.)
    result = hmm.fit_gaussian_hmm(features, state_count=2, covariance_type=covariance,
        restart_count=2, compute_candidate_k=False)
    recovered = np.asarray([state.emission_mean_uv[:2] for state in result.states])
    recovered = recovered[np.argsort(recovered[:, 0])]
    np.testing.assert_allclose(recovered, centers, atol=.08, rtol=0.)
    assert result.state_labels_per_bin[400] is None
    assert result.posterior_per_bin[400] is None
    assert result.valid_run_count == 2
    assert sum(t.outgoing_count for t in result.empirical_transitions) == 797
    assert all(state.emission_mean_uv[2] is None for state in result.states)
