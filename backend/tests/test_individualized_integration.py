"""Real recording API and live coordinator checks for the stateful cutover."""

from dataclasses import replace
import json
from time import monotonic, sleep
from types import SimpleNamespace

import numpy as np
import pytest

from app.algorithms.individualized.manifest import METRIC_FIELDS
from app.algorithms.cortical_hai.compute import ARRAY_UNITS

RUN_FIELDS = {**METRIC_FIELDS, "cortical_hai": tuple(ARRAY_UNITS)}
from app.scientific.individualized_state import LiveIapfLockState
from app.services.analysis.window_evidence import decode_window_evidence
from app.services.live_analysis.live_analysis_contracts import LiveAnalysisAlgorithmRegistry
from app.services.live_analysis.live_analysis_coordinator import LiveAnalysisCoordinator
from app.services.live_analysis.live_individualized_algorithms import LiveIndividualizedAlgorithm
from app.services.live_analysis.live_recording_access import LiveRecordingAccessSession, LiveSourceIdentity
from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
from on_demand_fixtures import configure_api, source_hashes


def wait_until(condition):
    deadline = monotonic() + 10
    while not condition():
        if monotonic() > deadline:
            raise AssertionError("stateful computation timed out")
        sleep(.005)


@pytest.mark.parametrize("algorithm_id", list(RUN_FIELDS))
def test_real_recording_full_cursor_and_static_provenance(tmp_path, monkeypatch, algorithm_id):
    from app.algorithms.individualized import runner
    monkeypatch.setattr(runner, "compute_iapf", lambda *args, **kwargs:
                        SimpleNamespace(value=10., quality="clean", failure=None))
    client, recording, windows, runs, root = configure_api(tmp_path, labels=["Fz", "Pz", "Oz"],
                                                         duration_s=48., realistic_alpha=True)
    hashes = source_hashes(root)
    config = dict(algorithm_id=algorithm_id, channels=["Fz-REF", "Pz-REF", "Oz-REF"], mode="dynamic",
                  time=dict(start_s=2, end_s=48), dynamic_window_s=30 if algorithm_id == "cortical_hai" else 4,
                  refresh_step_s=5 if algorithm_id == "cortical_hai" else 1)
    try:
        created = client.post("/api/runs", json=dict(recording_id=recording.id, analysis_type="official_algorithm", config=config))
        assert created.status_code == 202, created.text
        run = runs.process_next()
        assert run.status.value == "completed", run.error
        structured = run.result_summary["structured"]
        arrays = runs.base.artifacts.read_npz(runs.list_artifacts(run.run_id)[0])
        for endpoint in (48, 40, 44):
            ensured = client.post("/api/analysis-windows/ensure", json=dict(recording_id=recording.id,
                algorithm_id=algorithm_id, config=config, cursor_sample=endpoint * 200, request_id=f"cursor-{endpoint}"))
            assert ensured.status_code in (200, 202), ensured.text
            window_id = ensured.json()["window_id"]
            if algorithm_id != "cortical_hai":
                assert windows.repository.get_session(ensured.json()["session_id"]).configuration["_scientific_context"]["replay_context"]["reset_origin_sample"] == 400
            def finished():
                return client.get(f"/api/analysis-windows/{window_id}").json()["state"] not in ("queued", "preparing_source", "computing_window")
            wait_until(finished)
            result = client.get(f"/api/analysis-windows/{window_id}").json()
            assert result["state"] in ("ready", "unavailable"), result
            result = result["result"]
            actual_endpoint = client.get(f"/api/analysis-windows/{window_id}").json()["range"]["end_s"]
            index = list(arrays["axis_time_s"]).index(actual_endpoint)
            if result is None:
                assert all(np.isnan(arrays[field][index, 0]) for field in METRIC_FIELDS[algorithm_id])
                continue
            for field in RUN_FIELDS[algorithm_id]:
                expected = arrays[field][index]
                actual = np.asarray(result["arrays"][field], dtype=float)
                np.testing.assert_array_equal(actual, expected)
            assert result["evidence"] == decode_window_evidence(arrays["window_evidence_json"])[index]
        config["mode"] = "static"
        created = client.post("/api/runs", json=dict(recording_id=recording.id, analysis_type="official_algorithm", config=config))
        assert created.status_code == 202, created.text
        static = runs.process_next()
        assert static.status.value == "completed", static.error
        preview = client.get(f"/api/runs/{static.run_id}/structured-preview")
        assert preview.status_code == 200, preview.text
        if algorithm_id == "cortical_hai":
            assert preview.json()["official"]["scientific_pipeline"]["shared_preprocessing"]["applied_once"] is True
        else:
            assert preview.json()["official"]["individualized_state"]["iapf_locked"] is True
        assert source_hashes(root) == hashes
    finally:
        windows.close(wait=True)
        client.close()


class Locked:
    def through(self, source, *, origin_sample, **kwargs):
        rate = source.sampling_rate_hz
        state = LiveIapfLockState()
        for second in (30, 35, 40):
            state.observe(origin_sample + round(second * rate), 10., origin_sample=origin_sample, sfreq_hz=rate)
        # Real locking is tested separately; use an already matured dependency here.
        return state


@pytest.mark.parametrize("algorithm_id", list(METRIC_FIELDS))
def test_live_serial_delivery_gap_and_generation(tmp_path, algorithm_id):
    rate, origin = 200, 1000
    source = LiveRecordingAccessSession(LiveSourceIdentity("live", "stream", "schema"), rate,
                                       ("Fz", "Pz", "Oz"), ("V",) * 3, 14000)
    algorithm = LiveIndividualizedAlgorithm(algorithm_id, LiveScientificPreprocessingService(), Locked())
    coordinator = LiveAnalysisCoordinator(LiveAnalysisAlgorithmRegistry((algorithm,)), max_workers=1)
    time = np.arange(46 * rate) / rate
    values = np.column_stack([8e-6 * np.sin(2 * np.pi * f * time) + 2e-6 * np.sin(2 * np.pi * 19 * time)
                              for f in (6., 10., 10.)])
    source.append(origin, values, len(values))
    try:
        started = coordinator.start("live", source, algorithm_id, {})
        wait_until(lambda: coordinator.latest("live", algorithm_id).end_sample == origin + len(values))
        delivered = coordinator.on_samples("live", source)
        assert [item.end_s for item in delivered] == list(range(4, 47))
        assert all(item.generation == started.generation for item in delivered)
        assert all(value is None for value in delivered[0].payload["values"].values())
        assert any(value is not None for value in delivered[-1].payload["values"].values())
        active = coordinator._sessions[("live", algorithm_id)]
        before = active.config._state.generation
        block = source.read_samples(origin + 42 * rate, origin + 46 * rate, active.plan.channels)
        from app.services.recordings.sample_access_contract import UnavailableSampleInterval
        interval = UnavailableSampleInterval(block.start_sample, block.end_sample, "source_gap", ())
        missing = algorithm.calculate_from_source(source, replace(block, unavailable_intervals=(interval,)), active.config, origin)
        assert missing.state_epoch > before
        assert all(value is None for value in missing.values.values())
        restarted = coordinator.start("live", source, algorithm_id, {})
        assert restarted.generation > started.generation
    finally:
        coordinator.shutdown()


def test_montage_change_during_compute_cannot_publish_old_values():
    from threading import Event
    from pydantic import BaseModel
    from app.services.live_analysis.live_analysis_contracts import LiveWindowPlan
    entered, release = Event(), Event()
    class Config(BaseModel):
        pass
    class Result(BaseModel):
        state: str = "ready"
        values: list[float] = [1.]
    class Algorithm:
        algorithm_id = "blocked"
        def configure(self, source, config):
            return Config(), LiveWindowPlan(("Fz",), 800, 200)
        def calculate(self, *args):
            entered.set()
            assert release.wait(5)
            return Result()
    source = LiveRecordingAccessSession(LiveSourceIdentity("live", "s", "r"), 200, ("Fz",), ("V",), 2000)
    source.append(0, np.ones((800, 1)) * 1e-6, 800)
    coordinator = LiveAnalysisCoordinator(LiveAnalysisAlgorithmRegistry((Algorithm(),)))
    try:
        coordinator.start("live", source, "blocked", {})
        assert entered.wait(2)
        source.set_montage({"DerivedChannels": [{"Name": "Fz-REF", "PositiveLabel": "Fz", "NegativeKind": 0,
                                                "NegativeLabels": [], "DisplayOrder": 0}]}, 1, 800)
        release.set()
        wait_until(lambda: coordinator.latest("live", "blocked").revision > 0)
        result = coordinator.latest("live", "blocked")
        assert result.payload is None and result.failure["code"] == "LIVE_MONTAGE_CHANGED"
    finally:
        release.set()
        coordinator.shutdown()


@pytest.mark.parametrize("algorithm_id", list(RUN_FIELDS))
def test_concurrent_full_and_seek_keep_independent_state_and_cancel(tmp_path, monkeypatch, algorithm_id):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from app.algorithms.individualized import runner
    from app.models.run import RunCreateRequest
    from app.services.analysis.runs.run_execution_context import RunExecutionContext
    from combined_strategy_support import uncached_full, compare_arrays
    monkeypatch.setattr(runner, "compute_iapf", lambda *args, **kwargs:
                        SimpleNamespace(value=10., quality="clean", failure=None))
    client, recording, windows, runs, _ = configure_api(tmp_path, labels=["Fz", "Pz", "Oz"],
                                                       duration_s=48., realistic_alpha=True)
    config = dict(algorithm_id=algorithm_id, channels=["Fz-REF", "Pz-REF", "Oz-REF"], mode="dynamic",
                  time=dict(start_s=0, end_s=48), dynamic_window_s=30 if algorithm_id == "cortical_hai" else 4,
                  refresh_step_s=5 if algorithm_id == "cortical_hai" else 1)
    entered, release = Event(), Event()
    original = RunExecutionContext.window_completed
    def block(control):
        original(control)
        if control.completed == 1:
            entered.set()
            assert release.wait(15)
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        _, _, expected = uncached_full(runs, recording, config)
        monkeypatch.setattr(RunExecutionContext, "window_completed", block)
        run = runs.enqueue(RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config=config))
        future = pool.submit(runs.process_next)
        assert entered.wait(10)
        ensured = client.post("/api/analysis-windows/ensure", json=dict(recording_id=recording.id,
            algorithm_id=algorithm_id, config=config, cursor_sample=48 * 200)).json()
        def ready():
            return client.get(f"/api/analysis-windows/{ensured['window_id']}").json()["state"] == "ready"
        wait_until(ready)
        preview = client.get(f"/api/analysis-windows/{ensured['window_id']}").json()
        for field in RUN_FIELDS[algorithm_id]:
            actual = np.asarray(preview["result"]["arrays"][field], dtype=float)
            np.testing.assert_array_equal(actual, expected[field][-1])
        windows.cancel_subscription(ensured["subscription_id"])
        assert runs.get(run.run_id).status.value == "running"
        release.set()
        completed = future.result(timeout=20)
        assert completed.status.value == "completed", completed.error
        compare_arrays(runs.base.artifacts.read_npz(runs.list_artifacts(run.run_id)[0]), expected)
    finally:
        release.set()
        pool.shutdown(wait=True)
        windows.close(wait=True)
        client.close()


def test_real_live_iapf_dependency_locks_without_stub():
    from app.services.live_analysis.live_iapf_lock import LiveIapfLockOwner
    rate = 200
    from test_live_scalar_algorithms import _synthetic_eeg
    data = _synthetic_eeg(45, rate, ("Fz", "Pz", "Oz"))
    source = LiveRecordingAccessSession(LiveSourceIdentity("real-lock", "stream", "schema"), rate,
                                       ("Fz", "Pz", "Oz"), ("V",) * 3, len(data))
    source.append(0, data, len(data))
    state = LiveIapfLockOwner(LiveScientificPreprocessingService()).through(
        source, origin_sample=0, endpoint=45 * rate, notch_hz=50.)
    assert state.global_hz == pytest.approx(10., abs=.1)
    assert state.locked_at_sample == 40 * rate


def test_live_missing_fz_preserves_lock_and_healthy_fatigue_channels():
    rate = 200
    source = LiveRecordingAccessSession(LiveSourceIdentity("isolated", "stream", "schema"), rate,
                                       ("Fz", "Pz", "Oz"), ("V",) * 3, 12000)
    from test_live_scalar_algorithms import _synthetic_eeg
    values = _synthetic_eeg(48, rate, ("Fz", "Pz", "Oz"))
    values[-rate:, 0] = np.nan
    source.append(0, values, len(values))
    algorithm = LiveIndividualizedAlgorithm("fatigue_index", LiveScientificPreprocessingService(), Locked())
    config, _ = algorithm.configure(source, {})
    for second in range(4, 48):
        previous = algorithm.calculate_from_source(source, source.read_samples((second - 4) * rate, second * rate,
                    config.channels), config, 0)
    assert all(value is not None for value in previous.values.values())
    result = algorithm.calculate_from_source(source, source.read_samples(44 * rate, 48 * rate, config.channels), config, 0)
    assert result.values["Fz"] is None
    assert all(result.values[role] is not None for role in ("Pz", "Oz"))
    assert result.evidence["extensions"]["individualized_state"]["iapf_locked"] is True
    assert result.state_epoch == previous.state_epoch
