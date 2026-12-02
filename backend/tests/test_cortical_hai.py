"""Small numerical and execution-boundary checks for the new independent module."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from scipy.signal import welch

from app.algorithms.cortical_hai.compute import compute_cortical_hai, raw_hai
from app.algorithms.cortical_hai.runner import CorticalHaiAlgorithm
from app.algorithms.cortical_hai.spectrum import clean_time_spectrum, role_clean_mask
from app.algorithm_runtime.contracts import AlgorithmInputs
from app.algorithm_runtime.result_validation import validate_algorithm_result
from app.scientific.electrodes.analysis_roles import resolve_electrode_roles
from app.scientific.electrodes.signals import ElectrodeSignalWindow, pipeline_evidence
from app.scientific.primitives.aperiodic import AperiodicFit, fit_aperiodic


def _source(seconds=40, start=0):
    rate = 250.
    rng = np.random.default_rng(42)
    time = np.arange(round(seconds * rate)) / rate
    noise = rng.normal(0, 3e-6, (len(time), 3))
    values = noise + (np.sin(2 * np.pi * 10 * time) * 10e-6)[:, None]
    names = ("Fz-REF", "Pz-REF", "Oz-REF")
    plan = resolve_electrode_roles(names, ["Fz", "Pz", "Oz"])
    evidence = pipeline_evidence(plan, names, notch_hz=50., scope="whole_recording_before_window_slice")
    return ElectrodeSignalWindow(values, names, plan, rate, start, start + len(time), evidence)


def test_aperiodic_and_hai_match_independent_analytic_spectra():
    frequencies = np.arange(1., 30.25, .25)
    psd = 1e-10 / frequencies ** 1.7
    fit = fit_aperiodic(frequencies, psd)
    assert fit.reason is None
    assert fit.exponent == pytest.approx(1.7, abs=1e-4)
    assert fit.offset == pytest.approx(-10, abs=1e-4)
    beta = (frequencies >= 13) & (frequencies <= 25)
    low = (frequencies >= 1) & (frequencies <= 8)
    expected = np.log10(np.trapezoid(psd[beta], frequencies[beta]) / np.trapezoid(psd[low], frequencies[low]))
    assert raw_hai(frequencies, psd) == pytest.approx(expected, abs=1e-12)
    assert raw_hai(frequencies, np.zeros_like(psd)) is None
    assert fit_aperiodic(frequencies, np.zeros_like(psd)).reason == "invalid_fit_spectrum"


def test_clean_time_gate_threshold_short_runs_and_span_weighting():
    source = _source()
    values = source.values_v.copy()
    values[:2500, 0] = 151e-6  # 10/40 seconds bad => exactly 75% remains.
    marked = replace(source, values_v=values)
    mask = role_clean_mask(marked, "Fz")
    frequencies, actual, quality = clean_time_spectrum(values[:, :1], mask, source.sfreq_hz)
    assert quality["clean_ratio"] == .75
    assert quality["reason"] is None
    grid, expected = welch(values[2500:, 0], fs=250, window="hann", nperseg=1000, noverlap=500,
                            detrend="constant", scaling="density")
    np.testing.assert_allclose(actual[0], expected[(grid >= 1) & (grid <= 30)], rtol=1e-12)
    values[2500:3000, 0] = 151e-6
    _, psd, quality = clean_time_spectrum(values[:, :1], role_clean_mask(marked, "Fz"), 250)
    assert quality["reason"] == "low_quality"
    assert np.isnan(psd).all()
    boundary = replace(source, values_v=np.full_like(source.values_v, 150e-6))
    assert role_clean_mask(boundary, "Fz").all()
    short = np.ones(10000, dtype=bool)
    short[500:1000] = False  # first 2-second clean island must be absorbed.
    _, _, quality = clean_time_spectrum(source.values_v[:, :1], short, 250)
    assert quality["clean_samples"] == 9000


def test_pooled_support_and_channel_isolation_do_not_borrow_previous_values(monkeypatch):
    import app.algorithms.cortical_hai.compute as core

    source = _source()
    values = source.values_v.copy()
    values[:, 0] = np.nan
    values[:1500, 1] = 160e-6
    values[-1500:, 2] = 160e-6
    result = compute_cortical_hai(replace(source, values_v=values))
    assert result.quality == "partial"
    assert np.isnan(result.arrays["hai"][0])
    assert np.isfinite(result.arrays["hai"][1:]).all()
    # Each posterior role is 85% clean; their shared support is only 70%.
    assert result.arrays["clean_ratio"][1:3].tolist() == [.85, .85]
    assert result.arrays["clean_ratio"][3] == .7
    assert np.isnan(result.arrays["aperiodic_exponent"][3])
    monkeypatch.setattr(core, "fit_aperiodic", lambda *_: AperiodicFit(reason="specparam_fit_failed"))
    failed_fit = compute_cortical_hai(source)
    assert np.isfinite(failed_fit.arrays["hai"]).all()
    assert np.isnan(failed_fit.arrays["aperiodic_exponent"]).all()
    assert failed_fit.quality == "partial"


def test_runtime_static_dynamic_and_cursor_share_one_frame_contract():
    from app.algorithm_runtime.on_demand import DynamicSessionIdentity, DynamicWindowIdentity
    from app.models.official_algorithm_run import OfficialAlgorithmRunConfig

    source = _source()
    calls = []

    def load(**kwargs):
        calls.append(kwargs)
        start = int(np.floor(kwargs["start_s"] * source.sfreq_hz))
        end = start + round(kwargs["window_s"] * source.sfreq_hz)
        return replace(source, values_v=source.values_v[start:end], start_sample=start, end_sample=end)

    payload = SimpleNamespace(id="recording", channel_names=source.channel_names, sfreq_hz=250.,
                              duration_s=40., load_electrode_signals=load)
    module = CorticalHaiAlgorithm()
    official = OfficialAlgorithmRunConfig(
        algorithm_id="cortical_hai", channels=list(source.channel_names),
        time={"start_s": 0, "end_s": 40}, mode="dynamic",
    )
    config = module.config_model.model_validate(official.runtime_config())
    assert (config.window_s, config.step_s) == (30, 5)
    inputs = module.resolve_inputs(payload, config)
    series = module.execute_dynamic(inputs, config)
    validate_algorithm_result(series, module.manifest, "dynamic", module.requested_channels(config))
    np.testing.assert_array_equal(series.axes["time_s"], [30., 35., 40.])
    session = DynamicSessionIdentity(
        recording_id="recording", source_sha256="source", algorithm_id="cortical_hai",
        definition_id="definition", definition_version="1", scientific_version=module.manifest.scientific_version,
        implementation_identity=module.manifest.implementation_identity, configuration_sha256="config",
        window_policy_version=module.window_policy_version,
    )
    plan = module.plan_window(inputs, config, 10000, session)
    identity = DynamicWindowIdentity(**session.model_dump(), start_sample=plan.start_sample, end_sample=plan.end_sample)
    window = module.execute_window(inputs, config, plan, identity)
    for name in series.arrays:
        np.testing.assert_array_equal(window.arrays[name], series.arrays[name][-1])
    static = module.execute_static(inputs, config.model_copy(update={"mode": "static", "start_s": 10.}))
    validate_algorithm_result(static, module.manifest, "static", list(source.channel_names))
    assert all(call["roles"] == ("Fz", "Pz", "Oz") for call in calls)


def test_live_adapter_uses_same_core_and_serializes_unavailable_as_null():
    from app.services.live_analysis.live_cortical_hai_algorithm import LiveCorticalHaiAlgorithm
    from app.services.live_analysis.live_recording_access import LiveRecordingAccessSession, LiveSourceIdentity
    from app.services.live_analysis.live_electrode_source import prepare_live_electrode_signals

    source = _source(seconds=30)
    session = LiveRecordingAccessSession(LiveSourceIdentity("acquisition", "stream", "schema"),
                                         250., source.channel_names, ("V",) * 3, 10000)
    session.append(5000, source.values_v, 7500)
    algorithm = LiveCorticalHaiAlgorithm()
    config, plan = algorithm.configure(session, {})
    block = session.read_samples(5000, 12500, plan.channels)
    result = algorithm.calculate("acquisition", block, config, 5000)
    prepared = prepare_live_electrode_signals(algorithm._preprocessor, "acquisition", block, roles=["Fz", "Pz", "Oz"],
                                             hardware_reference="acquisition")
    reference = compute_cortical_hai(prepared)
    assert result.time_s == 30
    assert result.provenance["offline_equivalent"] is False
    for name, actual in result.values.model_dump().items():
        np.testing.assert_array_equal(actual, reference.arrays[name])
    invalid_block = replace(block, source_identity=replace(block.source_identity, stream_revision="missing"),
                            values_v=np.full_like(block.values_v, np.nan))
    missing = algorithm.calculate("acquisition", invalid_block, config, 5000)
    assert missing.state == "unavailable"
    assert missing.values.hai == [None] * 3
    assert '"hai":[null,null,null]' in missing.model_dump_json()
    from app.services.live_analysis.live_recording_access import LiveRecordingAccessError
    stale = replace(block, source_identity=replace(block.source_identity, montage_revision=1))
    with pytest.raises(LiveRecordingAccessError, match="导联修订号"):
        algorithm.calculate("acquisition", stale, config, 5000)


def test_live_mislabelled_bipolar_formula_is_rejected():
    from app.services.live_analysis.live_cortical_hai_algorithm import LiveCorticalHaiAlgorithm
    from app.services.live_analysis.live_recording_access import (
        LiveRecordingAccessError, LiveRecordingAccessSession, LiveSourceIdentity,
    )

    session = LiveRecordingAccessSession(LiveSourceIdentity("acquisition", "stream", "schema"),
                                         250., ("Fz", "Pz", "Oz", "Cz"), ("V",) * 4, 10000)
    session.set_montage({"DerivedChannels": [
        {"Name": f"{role}-AVG", "PositiveLabel": role, "NegativeLabels": ["Cz"] if role == "Fz" else [],
         "NegativeKind": 1 if role == "Fz" else 0, "DisplayOrder": index}
        for index, role in enumerate(("Fz", "Pz", "Oz"))
    ]}, 1, 0)
    with pytest.raises(LiveRecordingAccessError, match="ELECTRODE_ROLES_UNAVAILABLE"):
        LiveCorticalHaiAlgorithm().configure(session, {})


def test_coordinator_preserves_valid_roles_when_one_channel_has_missing_samples():
    from app.services.live_analysis.live_analysis_contracts import LiveAnalysisAlgorithmRegistry
    from app.services.live_analysis.live_analysis_coordinator import LiveAnalysisCoordinator
    from app.services.live_analysis.live_cortical_hai_algorithm import LiveCorticalHaiAlgorithm
    from app.services.live_analysis.live_recording_access import LiveRecordingAccessSession, LiveSourceIdentity

    source = _source(seconds=30)
    values = source.values_v.copy()
    values[100, 0] = np.nan
    session = LiveRecordingAccessSession(LiveSourceIdentity("acquisition", "stream", "schema"),
                                         250., source.channel_names, ("V",) * 3, 10000)
    session.append(0, values, len(values))
    algorithm = LiveCorticalHaiAlgorithm()
    config, plan = algorithm.configure(session, {})
    active = SimpleNamespace(source=session, algorithm=algorithm, config=config, plan=plan, first_sample=0,
                             montage_revision=0, revision=1)
    coordinator = LiveAnalysisCoordinator(LiveAnalysisAlgorithmRegistry((algorithm,)))
    try:
        envelope = coordinator._calculate(active, 0, len(values), 0, 1)
        assert envelope.state == "partial"
        assert envelope.payload["values"]["hai"][0] is None
        assert all(value is not None for value in envelope.payload["values"]["hai"][1:])
    finally:
        coordinator.shutdown()


def test_persisted_run_keeps_role_arrays_and_pipeline_evidence(tmp_path, monkeypatch):
    import json
    from app.bootstrap import build_builtin_registry
    from app.models.run import RunCreateRequest, RunStatus
    from app.persistence import connect_database
    from app.services.analysis.runs.runs import RunService
    from tests.test_spectrum_service import _provide_data, _service

    recordings, recording = _service(tmp_path)
    source = _source()
    with connect_database(recordings.database_path) as connection:
        connection.execute("UPDATE recordings SET sfreq = 250, duration_s = 40, channels_json = ? WHERE id = ?",
                           (json.dumps(source.channel_names), recording.id))
    _provide_data(monkeypatch, recordings, source.values_v, 250, source.channel_names)
    service = RunService(recordings, recordings.database_path, tmp_path / "artifacts", algorithm_registry=build_builtin_registry())
    run = service.create(RunCreateRequest(recording_id=recording.id, analysis_type="official_algorithm", config={
        "algorithm_id": "cortical_hai", "channels": list(source.channel_names),
        "time": {"start_s": 0, "end_s": 40}, "mode": "dynamic",
    }))
    assert run.status is RunStatus.COMPLETED, run.error
    arrays = service.artifacts.read_npz(service.list_artifacts(run.run_id)[0])
    assert arrays["hai"].shape == (3, 3)
    structured = run.result_summary["structured"]
    assert structured["channel_order"] == list(source.channel_names)
    from app.services.analysis.results.analysis_provenance import serialize_analysis_run
    projected = serialize_analysis_run(run, algorithm_registry=service.algorithm_runtime_registry)
    pipeline = next(item["data"] for item in projected["analysis_provenance"]["extensions"]
                    if item["kind"] == "scientific_pipeline")
    assert pipeline["shared_preprocessing"]["applied_once"] is True
    assert pipeline["algorithm_spectrum"]["fit_range_hz"] == [3., 30.]
