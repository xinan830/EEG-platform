"""Deterministic state, independent reference formulas, replay and live ordering."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.algorithm_runtime.contracts import AlgorithmInputs
from app.algorithm_runtime.executor import AlgorithmRuntime
from app.algorithms.fatigue_index.runner import FatigueIndexAlgorithm
from app.algorithms.cortical_hai.runner import CorticalHaiAlgorithm
from app.algorithms.meditation_feedback.runner import MeditationFeedbackAlgorithm
from app.algorithms.brainbeat.individualized_runner import IndividualizedBrainbeatAlgorithm
from app.algorithms.individualized.config import IndividualizedConfig
from app.algorithms.individualized.metrics import brainbeat, fatigue, meditation
from app.algorithms.individualized.spectrum import MetricSpectra
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.scientific.electrodes.signals import ElectrodeSignalWindow, pipeline_evidence
from app.scientific.individualized_state import IndividualizedMetricState, LiveIapfLockState, LogEmaState
from app.services.analysis.windows.stateful_replay import StatefulReplayStore


NAMES = ("Fz", "Pz", "Oz")


def test_lock_bad_duplicate_and_time_grid():
    state = LiveIapfLockState()
    assert not state.observe(6000, 9., origin_sample=0, sfreq_hz=200)
    assert not state.observe(6000, 13., origin_sample=0, sfreq_hz=200)
    assert not state.observe(7000, None, origin_sample=0, sfreq_hz=200)
    assert not state.observe(8000, 11., origin_sample=0, sfreq_hz=200)
    assert state.observe(9000, 10., origin_sample=0, sfreq_hz=200)
    assert state.global_hz == 10.
    assert not state.evidence(8000)["iapf_locked"]
    assert state.evidence(9000)["iapf_locked"]
    with pytest.raises(ValueError, match="GRID"):
        state.observe(9100, 10., origin_sample=0, sfreq_hz=200)
    assert LiveIapfLockState.model_validate_json(state.model_dump_json()) == state


def test_ema_warmup_missing_and_finite_state():
    state = LogEmaState()
    assert state.update_log(np.log(2)) == (None, "warmup")
    assert state.update_log(None) == (None, "invalid_power")
    assert state.update_log(np.log(4)) == (None, "warmup")
    assert state.update_log(np.log(8))[0] == pytest.approx(4.)
    before = state.log_value
    assert state.update_log(float("inf"))[0] is None
    assert state.log_value == before
    assert state.update_log(np.log(16))[0] == pytest.approx(np.exp(.15 * np.log(16) + .85 * np.log(4)))
    with pytest.raises(ValueError):
        LogEmaState.model_validate({"pending": [float("nan")]})


class Recording:
    id = "stateful-fixture"
    reference = "hardware"
    channel_names = NAMES
    sfreq_hz = 200.
    duration_s = 100.

    def __init__(self, directory):
        self.store = StatefulReplayStore(directory)
        rng = np.random.default_rng(347)
        time = np.arange(20000) / self.sfreq_hz
        self.data = np.column_stack([8e-6 * np.sin(2 * np.pi * frequency * time) +
                                     3e-6 * np.sin(2 * np.pi * 19 * time) + rng.normal(0, 1e-6, time.size)
                                     for frequency in (6., 10., 10.)])

    def individualized_source_identity(self):
        return {"recording_id": self.id, "source_sha256": "frozen-synthetic-v1", "reference": self.reference}

    def replay_individualized(self, *args, **kwargs):
        return self.store.replay(*args, **kwargs)

    def load_electrode_signals(self, *, roles, channels, start_s, window_s, notch_hz):
        names = self.channel_names
        plan = resolve_electrode_roles(names, roles)
        start, count = int(np.floor(start_s * 200)), round(window_s * 200)
        return ElectrodeSignalWindow(self.data[start:start + count], names, plan, 200., start, start + count,
            pipeline_evidence(plan, names, notch_hz=notch_hz, scope="whole_recording_before_window_slice"))


@pytest.fixture
def recording(tmp_path, monkeypatch):
    from app.algorithms.individualized import runner
    monkeypatch.setattr(runner.IapfAlgorithm, "load_roi_spectrum", lambda *args, **kwargs: (None, None))
    monkeypatch.setattr(runner, "compute_iapf", lambda *args, **kwargs:
                        SimpleNamespace(value=10., quality="clean", failure=None))
    return Recording(tmp_path)


@pytest.mark.parametrize("reference", ["REF", "AVG"])
@pytest.mark.parametrize("mode", ["static", "dynamic"])
@pytest.mark.parametrize("module_type", [
    FatigueIndexAlgorithm, MeditationFeedbackAlgorithm, IndividualizedBrainbeatAlgorithm, CorticalHaiAlgorithm,
])
def test_primary_outputs_against_tone_powers(recording, module_type, mode, reference):
    # Bin-centred tones have integrated power A²/2. CAR changes the amplitudes before squaring.
    amplitudes = 1e-6 * np.array([[7., 3., 2.], [2., 9., 4.], [3., 5., 8.]])
    if reference == "AVG":
        amplitudes -= amplitudes.mean(axis=0)
    times = np.arange(len(recording.data)) / recording.sfreq_hz
    recording.data = np.sin(2 * np.pi * times[:, None] * [6., 10., 20.]) @ amplitudes.T
    powers = amplitudes**2 / 2
    recording.channel_names = tuple(f"{role}-{reference}" for role in NAMES)
    recording.reference = reference
    total = powers.sum(axis=1)
    module = module_type()
    hai = module_type is CorticalHaiAlgorithm
    config = module.config_model(mode=mode, channels=list(recording.channel_names), start_s=0., end_s=45.,
                                 window_s=30. if hai else 4., step_s=5. if hai else 1.)
    inputs = module.resolve_inputs(recording, config)
    result = module.execute_dynamic(inputs, config) if mode == "dynamic" else module.execute_static(inputs, config)
    if hai:
        # Each 4 s Hann tone occupies three 0.25 Hz bins. All remaining bins
        # contribute the contract's 1e-20 V²/Hz floor, including trapezoid edges.
        beta = powers[:, 2] + (12 - .75) * 1e-20
        slow = powers[:, 0] + (7 - .75) * 1e-20
        expected = {"hai": np.log10(beta / slow)}
    elif module_type is FatigueIndexAlgorithm:
        expected = {role: (row[0] + 1e-20) / (row[2] + 1e-20) for role, row in zip(NAMES, powers)}
    elif module_type is IndividualizedBrainbeatAlgorithm:
        theta = powers[0, 0] / (total[0] + 1e-20)
        alpha = powers[1, 1] / (total[1] + 1e-20)
        expected = {"brainbeat": (theta + 1e-20) / (alpha + 1e-20)}
    else:
        alpha = powers[1:, 1].sum() / total[1:].sum()
        expected = {"relaxation": 100 / (1 + np.exp(-((alpha - .15) / .055)))}
    for key, reference_value in expected.items():
        observed = result.arrays[key]
        if mode == "dynamic":
            if not hai:
                first_ready = 36 if module_type is MeditationFeedbackAlgorithm else 38
                assert np.isnan(observed[:first_ready]).all()
                observed = observed[first_ready:]
            reference_value = np.broadcast_to(reference_value, observed.shape)
        np.testing.assert_allclose(observed, reference_value, rtol=1e-8, atol=1e-12)


@pytest.mark.parametrize("module_type", [FatigueIndexAlgorithm, MeditationFeedbackAlgorithm, IndividualizedBrainbeatAlgorithm])
def test_full_cold_hot_backward_and_static_match(recording, module_type):
    module = module_type()
    config = IndividualizedConfig(mode="dynamic", channels=list(NAMES), start_s=0., end_s=55., window_s=4., step_s=1.)
    inputs = module.resolve_inputs(recording, config)
    full = module.execute_dynamic(inputs, config)
    assert len(full.axes["time_s"]) == 52
    assert all(np.isnan(values[:36]).all() for values in full.arrays.values())
    for index in (51, 35, 45, 37, 51):
        cursor = module._replay(inputs, config, index)
        for name in full.arrays:
            np.testing.assert_array_equal(cursor.arrays[name], full.arrays[name][index])
        assert cursor.evidence == full.windows[index].evidence
    static = module.execute_static(inputs, config.model_copy(update={"mode": "static"}))
    for name in full.arrays:
        np.testing.assert_array_equal(static.arrays[name], full.arrays[name][-1])
    AlgorithmRuntime.validate_config(module=module, config=config.model_dump())
    from app.algorithm_runtime.result_validation import validate_algorithm_result
    validate_algorithm_result(full, module.manifest, "dynamic", list(NAMES))
    assert list(recording.store.directory.glob("replay-*.json"))


def test_corrupt_checkpoint_and_cancel_never_publish(recording):
    module = FatigueIndexAlgorithm()
    config = IndividualizedConfig(mode="dynamic", channels=list(NAMES), start_s=0, end_s=70, window_s=4, step_s=1)
    inputs = module.resolve_inputs(recording, config)
    expected = module._replay(inputs, config, 60)
    for path in recording.store.directory.glob("replay-*.json"):
        path.write_text('{"state": "broken"}')
    actual = module._replay(inputs, config, 60)
    for name in expected.arrays:
        np.testing.assert_array_equal(actual.arrays[name], expected.arrays[name])
    from app.services.analysis.windows.stateful_replay import ReplayCheckpoint
    for path in recording.store.directory.glob("replay-*.json"):
        ReplayCheckpoint.model_validate_json(path.read_bytes())
        path.unlink()
    calls = 0
    def cancel():
        nonlocal calls
        calls += 1
        if calls > 65:
            raise RuntimeError("cancelled")
    with pytest.raises(RuntimeError, match="cancelled"):
        module._replay(inputs, config, 60, check_cancelled=cancel)
    assert not list(recording.store.directory.glob("replay-*.json"))


def test_range_origin_and_checkpoint_identity_do_not_mix(recording):
    module = FatigueIndexAlgorithm()
    config = IndividualizedConfig(mode="dynamic", channels=list(NAMES), start_s=10, end_s=65, window_s=4, step_s=1)
    inputs = module.resolve_inputs(recording, config)
    result = module.execute_dynamic(inputs, config)
    assert result.axes["time_s"][0] == 14.
    assert result.windows[35].evidence["extensions"]["individualized_state"]["iapf_locked"] is False
    assert result.windows[36].evidence["extensions"]["individualized_state"]["locked_at_sample"] == 10000


def test_meditation_pools_powers_before_ratio_and_both_invalid_null():
    frequencies = np.arange(1., 30.5, .5)
    fz = np.ones(frequencies.shape)
    pz, oz = fz.copy(), fz.copy() * 10
    pz[(frequencies >= 9) & (frequencies <= 11)] *= 20
    spectra = MetricSpectra(frequencies, {"Fz": fz, "Pz": pz, "Oz": oz}, {})
    state = IndividualizedMetricState(origin_sample=0)
    frame = meditation(spectra, state, 10.)
    mask = (frequencies >= 9) & (frequencies <= 11)
    pooled = (pz + oz) / 2
    ratio = np.trapezoid(pooled[mask], frequencies[mask]) / np.trapezoid(pooled, frequencies)
    assert frame.values["relaxation"] == pytest.approx(100 / (1 + np.exp(-(ratio - .15) / .055)))
    assert frame.values["rhythm_stability"] is None
    invalid = meditation(MetricSpectra(frequencies, {}, dict.fromkeys(NAMES, "non_finite")), state, 10.)
    assert all(value is None for value in invalid.values.values())
    assert invalid.diagnostics["component_weights"] == {"stability": 0., "spatial_distribution": 0.}


def test_fatigue_independent_channels_and_reference_log_ema():
    frequencies = np.arange(1., 30.5, .5)
    psd = np.ones(frequencies.shape)
    theta = (frequencies >= 4) & (frequencies <= 8)
    beta = (frequencies >= 12) & (frequencies <= 30)
    expected = np.trapezoid(psd[theta], frequencies[theta]) / np.trapezoid(psd[beta], frequencies[beta])
    state = IndividualizedMetricState(origin_sample=0)
    for _ in range(3):
        frame = fatigue(MetricSpectra(frequencies, {"Pz": psd, "Oz": psd}, {"Fz": "non_finite"}), state, 10.)
    assert frame.values["Fz"] is None
    assert frame.values["Pz"] == pytest.approx(expected)
    assert frame.values["Oz"] == pytest.approx(expected)


def test_replay_identity_and_semantic_validation(tmp_path):
    store = StatefulReplayStore(tmp_path)
    seed = IndividualizedMetricState(origin_sample=100)
    def advance(state, index):
        state.processed_endpoint = 104 + index
        return index
    options = dict(check_cancelled=lambda: None,
                   validate_checkpoint=lambda state, index: state.origin_sample == 100 and state.processed_endpoint == 104 + index)
    store.replay({"source": "first"}, 60, seed, advance, **options)
    called = []
    def track(state, index):
        called.append(index)
        return advance(state, index)
    assert store.replay({"source": "first"}, 45, seed, track, **options)[0] == 45
    assert called[0] == 30
    called.clear()
    store.replay({"source": "different"}, 45, seed, track, **options)
    assert called[0] == 0


def test_shared_live_lock_card_order_does_not_expose_future(monkeypatch):
    from app.services.live_analysis.live_iapf_lock import LiveIapfLockOwner
    class Source:
        sampling_rate_hz, montage_revision = 200., 1
        channel_names = NAMES
        identity = SimpleNamespace(acquisition_session_id="live")
        def read_samples(self, start, end, channels):
            return SimpleNamespace(start_sample=start, end_sample=end)
    owner, source, called = LiveIapfLockOwner(None), Source(), []
    owner._estimator = SimpleNamespace(configure=lambda *args: (None, SimpleNamespace(channels=NAMES)),
        calculate=lambda session, block, config, origin:
            (called.append(block.end_sample) or SimpleNamespace(value=10., state="ready", quality="clean")))
    locked = owner.through(source, origin_sample=0, endpoint=10000, notch_hz=50.)
    assert locked.global_hz == 10.
    earlier = owner.through(source, origin_sample=0, endpoint=7000, notch_hz=50.)
    assert earlier.global_hz is None and earlier.candidates == [10., 10.]
    owner.through(source, origin_sample=0, endpoint=10000, notch_hz=50.)
    assert called == [6000, 7000, 8000]


def test_brainbeat_raw_and_flat_have_independent_ema_and_current_fit(monkeypatch):
    from app.algorithms.individualized import metrics
    frequencies = np.arange(1., 30.5, .5)
    fz = np.ones(frequencies.shape) * 2e-12
    pz = np.ones(frequencies.shape) * 3e-12
    fz[(frequencies >= 4) & (frequencies <= 8)] *= 4
    pz[(frequencies >= 8) & (frequencies <= 12)] *= 2
    spectra = MetricSpectra(frequencies, {"Fz": fz, "Pz": pz}, {"Oz": "non_finite"})
    monkeypatch.setattr(metrics, "fit_aperiodic", lambda *args: SimpleNamespace(
        offset=-13., exponent=0., reason=None))
    def integral(psd, lo, hi):
        mask = (frequencies >= lo) & (frequencies <= hi)
        return np.trapezoid(psd[mask], frequencies[mask])
    def expected(a, b):
        theta = integral(a, 4, 8) / (integral(a, 1, 30) + 1e-20)
        alpha = integral(b, 8, 12) / (integral(b, 1, 30) + 1e-20)
        return np.exp(np.log(theta + 1e-20) - np.log(alpha + 1e-20))
    state = IndividualizedMetricState(origin_sample=0)
    for _ in range(3):
        frame = brainbeat(spectra, state, 10.)
    assert frame.values["brainbeat"] == pytest.approx(expected(fz, pz), rel=1e-10)
    assert frame.values["brainbeat_flat"] == pytest.approx(expected(fz - 1e-13, pz - 1e-13), rel=1e-10)
    previous = state.ema["brainbeat_flat"].model_copy(deep=True)
    monkeypatch.setattr(metrics, "fit_aperiodic", lambda *args: SimpleNamespace(reason="fit_failed"))
    failed = brainbeat(spectra, state, 10.)
    assert failed.values["brainbeat"] is not None and failed.values["brainbeat_flat"] is None
    assert state.ema["brainbeat_flat"].log_value == previous.log_value
    assert state.ema["brainbeat_flat"].pending == previous.pending
    assert state.ema["brainbeat_flat"].missing_frames == previous.missing_frames + 1
