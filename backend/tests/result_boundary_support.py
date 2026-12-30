"""Deterministic synthetic Run snapshots for result-boundary regression."""

import hashlib
import json
import re

import numpy as np

from app.services.analysis.results.analysis_provenance import build_analysis_provenance
from test_official_algorithm_runs import _request, _service
from tests.access_fixtures import array_access_session


# Stateful structured modules have separate replay/API acceptance in test_individualized_integration.py.
ALGORITHM_IDS = (
    "band_ratio", "brainbeat", "faa", "iapf", "peak_frequency",
    "psd", "rbp", "stft", "theta_beta",
)


def snapshot_run(tmp_path, algorithm_id, mode, rejected, provenance_builder=build_analysis_provenance):
    service, recording_id = _service(tmp_path, sfreq_hz=200.0)
    recording = service.recordings.require_recording(recording_id)
    with service.recordings.open_access_session(recording) as session:
        original_values = session.read_samples(0, session.sample_count).values_v
        rate, channels = session.sampling_rate_hz, list(session.channel_names)
    values = original_values * (30 if rejected else 1)

    service.recordings.open_access_session = lambda item, **_kwargs: array_access_session(
        item, values, rate, channels,
    )
    request = _request(recording_id, algorithm_id, dynamic=mode == "dynamic")
    if algorithm_id == "band_ratio":
        request.config.update(numerator_low_hz=8, numerator_high_hz=13,
                              denominator_low_hz=13, denominator_high_hz=30)
    if algorithm_id == "peak_frequency":
        request.config.update(low_hz=8, high_hz=13)
    if algorithm_id in {"brainbeat", "brainbeat_individualized"}:
        request.config["secondary_channel"] = "Pz"
    if algorithm_id == "faa" and mode == "dynamic":
        request.config["dynamic_window_s"] = 20
    run = service.create(request)
    assert run.status.value in {"completed", "gate_failed"}, run.error
    artifacts = service.list_artifacts(run.run_id)
    artifact = artifacts[0] if artifacts else None
    if artifact is not None:
        service.artifacts.verify(artifact)
    arrays = service.artifacts.read_npz(artifact) if artifact else {}
    summary = {key: value for key, value in run.result_summary.items() if key != "artifacts"}
    if provenance_builder is build_analysis_provenance:
        provenance = provenance_builder(run, algorithm_registry=service.algorithm_runtime_registry)
    else:
        provenance = provenance_builder(run)
    # These are storage allocation/cache addresses, not scientific coordinates.
    # Retain the immutable Definition version and all scientific identity fields.
    provenance["official_algorithm_identity"]["definition_id"] = "<allocated-definition-id>"
    provenance["scientific_cache_key"] = "<allocated-cache-key>"
    snapshot = {
        "input": {"sha256": hashlib.sha256(values.astype("<f8").tobytes()).hexdigest(),
                  "sfreq_hz": rate, "channel_order": channels, "unit": "V"},
        "config": request.config, "resolved_config": run.config, "status": run.status.value,
        "error": run.error.model_dump(mode="json") if run.error else None,
        "summary": summary,
        "analysis_provenance": provenance,
        "artifact_metadata": {"kind": artifact.kind, "unit": artifact.unit,
                              "shape": artifact.shape, "media_type": artifact.media_type} if artifact else None,
    }
    return snapshot, arrays


def compare_value(actual, expected, *, path="$", errors=None):
    """Exact metadata comparison with tolerances only for numeric values."""
    errors = errors if errors is not None else []
    if isinstance(expected, dict):
        assert isinstance(actual, dict), path
        extra_keys = set(actual) - set(expected)
        if not (
            (path == "$" and extra_keys == {"analysis_provenance"})
            or (
                path == "$.analysis_provenance"
                and extra_keys <= {"effective_evidence", "input_digest", "execution_snapshot"}
            )
        ):
            assert actual.keys() == expected.keys(), path
        for key in expected:
            compare_value(actual[key], expected[key], path=f"{path}.{key}", errors=errors)
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), path
        for index, value in enumerate(expected):
            compare_value(actual[index], value, path=f"{path}[{index}]", errors=errors)
    elif isinstance(expected, (float, int)) and not isinstance(expected, bool):
        # Coordinates, counts and identities must remain exact. Only output
        # scientific values/intermediates may use the frozen numerical tolerance.
        numeric = any(part in path for part in (
            ".value", "power", "psd", "band_power", "ratio", "peak_hz", "cog", "r_squared", "error",
            "denominator_uv2", "alpha_relative_excess",
        ))
        if numeric:
            passed = bool(np.isclose(actual, expected, rtol=1e-10, atol=1e-20, equal_nan=True))
            delta = abs(actual - expected)
            errors.append({"path": path, "absolute_error": delta,
                           "relative_error": delta / abs(expected) if expected else (0.0 if delta == 0 else float("inf")),
                           "passed": passed})
            assert passed, (path, actual, expected)
        else:
            assert actual == expected, (path, actual, expected)
    else:
        if path.endswith((".numpy_version", ".scipy_version", ".mne_version")):
            return
        if path.endswith(".montage_id") and isinstance(expected, str) and re.fullmatch(r"raw-recording:[0-9a-f]{32}", expected):
            assert isinstance(actual, str) and re.fullmatch(r"raw-recording:[0-9a-f]{32}", actual), path
            return errors
        assert actual == expected, (path, actual, expected)
    return errors


def canonical_json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def validate_current_scalar_reference(snapshot, arrays):
    """Check changed scalar contracts from raw samples using the separate audit reference."""
    from types import SimpleNamespace
    from scripts import recording_audit_reference as ref

    identifier = snapshot["config"]["algorithm_id"]
    if identifier not in {"iapf", "theta_beta", "brainbeat", "brainbeat_individualized"}:
        return
    fs = 200.0
    time = np.arange(6000) / fs
    alpha = 12e-6 * np.sin(2 * np.pi * 10 * time)
    raw = np.column_stack((8e-6 * np.sin(2 * np.pi * 6 * time) + alpha, alpha * 1.1,
                           alpha * 1.2, alpha * .8, alpha * 1.6))
    if snapshot["input"]["sha256"] != hashlib.sha256(raw.astype("<f8").tobytes()).hexdigest():
        raw *= 30
    assert snapshot["input"]["sha256"] == hashlib.sha256(raw.astype("<f8").tobytes()).hexdigest()
    prepared = ref.filtered(raw, fs, 1, 50, 50)
    selected = [2] if identifier == "theta_beta" else [0, 1] if identifier.startswith("brainbeat") else [1]
    dynamic = snapshot["config"]["mode"] == "dynamic"
    bounds = [(end - 20, end) for end in range(20, 31)] if dynamic else [(0, 30)]
    expected = []
    for start, end in bounds:
        freq, density, _, _ = ref.welch(prepared[round(start * fs):round(end * fs), selected],
                                       fs, 1, 50 if identifier == "theta_beta" else 30)
        if identifier == "brainbeat_individualized":
            _, roi_density, _, _ = ref.welch(prepared[round(start * fs):round(end * fs), [1]], fs, 1, 30)
            peak = ref.iapf_specparam(freq, roi_density)
            if peak is None:
                expected.append(None)
            else:
                theta = (max(4, peak - 6), peak - 2)
                power = lambda row, a, b: ref.integrate(freq, row, a, b)
                rel_t = power(density[0], *theta) / (power(density[0], 1, 30) + 1e-20)
                rel_a = power(density[1], peak - 2, peak + 2) / (power(density[1], 1, 30) + 1e-20)
                expected.append(rel_t / (rel_a + 1e-20))
        else:
            expected.append(ref.scalar(identifier, freq, density, SimpleNamespace(frequency_mode="standard")))
    wanted = np.array([np.nan if item is None else item for item in expected])
    if not dynamic and expected == [None] and snapshot["status"] == "gate_failed":
        assert snapshot["error"] is not None
        assert not arrays
        return
    np.testing.assert_allclose(arrays["metric_values" if dynamic else "metric_value"], wanted,
                               rtol=1e-10, atol=1e-20, equal_nan=True)
    if dynamic:
        np.testing.assert_array_equal(arrays["metric_time_s"], [end for _, end in bounds])
