"""Replay research-stage HTTP analyses against a private, unchanged WPF recording.

Signals remain float64 V, recording-absolute seconds and declared channel order.
Artifacts/ICA test decisions stay in the ignored output directory. A saved ICA
decision is a simulated test action, never a confirmation in the user's catalog.
"""

from __future__ import annotations

import argparse
import copy
from dataclasses import asdict
import hashlib
from importlib.metadata import version
import json
import logging
import os
from pathlib import Path
import platform
import sys
from time import perf_counter
import traceback


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def save(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def static_rejection_expected(inspection, baseline):
    """Only complete epochs and selected channels contribute to the static matrix."""
    start = round(baseline["actual_start_s"] * baseline["sfreq_hz"])
    end = start + baseline["epoch_count"] * round(baseline["epoch_s"] * baseline["sfreq_hz"])
    selected = {name.casefold() for name in baseline["channels"]}
    return any(
        segment["start_sample"] < end and segment["end_sample"] > start
        and (not segment.get("channels") or selected.intersection(c.casefold() for c in segment["channels"]))
        for segment in inspection["segments"]
    )


def verify(module, result):
    """Check mathematical/result contracts without treating real EEG as ground truth."""
    import numpy as np
    from scipy.stats import false_discovery_control

    checks = {}
    if module == "entropy":
        metrics = [row[key] for row in result["channels"] for key in ("permutation_entropy", "spectral_entropy")]
        checks["available_metrics"] = sum(row["available"] for row in metrics)
        assert checks["available_metrics"] > 0
        assert all(0 <= row["median"] <= 1 for row in metrics if row["available"])
        checks["normalized_bounds"] = True
    elif module == "static_connectivity":
        matrix = np.asarray(result["matrix"], dtype=np.float64)
        assert matrix.ndim == 2 and matrix.shape[0] == matrix.shape[1] == len(result["channels"])
        assert np.isfinite(matrix).all() and np.all((matrix >= 0.0) & (matrix <= 1.0))
        np.testing.assert_allclose(matrix, matrix.T, rtol=0, atol=1e-12)
        np.testing.assert_allclose(np.diag(matrix), 0.0, rtol=0, atol=1e-12)
        upper = matrix[np.triu_indices(matrix.shape[0], k=1)]
        np.testing.assert_allclose(result["mean_strength"], np.mean(upper), rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose(result["max_strength"], np.max(upper), rtol=1e-12, atol=1e-12)
        assert result["clean_epoch_count"] >= 5 and result["epoch_count"] >= result["clean_epoch_count"]
        assert len(result["edges"]) == upper.size
        checks.update(matrix_shape=list(matrix.shape), epoch_count=result["epoch_count"],
                      clean_epoch_count=result["clean_epoch_count"], symmetric_bounded_zero_diagonal=True)
    elif module == "microstates":
        classes = result["classes"]
        assert len(classes) == result["n_clusters"] and result["used_gfp_peak_count"] >= 50
        coverage = [row["coverage_ratio"] for row in classes]
        assert all(np.isfinite(coverage)) and all(0.0 <= value <= 1.0 for value in coverage)
        np.testing.assert_allclose(sum(coverage), 1.0, rtol=0, atol=1e-6)
        assert 0.0 <= result["global_gev"] <= 1.0 + 1e-9
        assert result["global_gev"] <= sum(row["gev"] for row in classes) + 1e-8
        transition = np.asarray(result["transition_matrix"], dtype=np.float64)
        assert transition.shape == (result["n_clusters"], result["n_clusters"])
        assert np.isfinite(transition).all() and np.all((transition >= 0.0) & (transition <= 1.0))
        np.testing.assert_allclose(np.diag(transition), 0.0, rtol=0, atol=1e-12)
        for row in transition:
            assert abs(float(row.sum()) - 1.0) < 1e-8 or float(row.sum()) == 0.0
        segments = result["segments"]
        assert all(row["end_ms"] >= row["start_ms"] for row in segments)
        assert all(a["end_ms"] <= b["start_ms"] + 0.02 for a, b in zip(segments, segments[1:]))
        checks.update(gfp_peaks=result["gfp_peak_count"], used_gfp_peaks=result["used_gfp_peak_count"],
                      global_gev=result["global_gev"], coverage_sum=sum(coverage),
                      segment_count=len(segments), time_ordered=True)
    elif module == "pac":
        ps, qs = [], []
        valid = significant = tested = 0
        for row in result["channels"]:
            valid += row["valid_cell_count"]
            tested += row["tested_cell_count"]
            significant += sum(sum(line) for line in row["significant_matrix"])
            for pm, qm in zip(row["p_value_matrix"], row["q_value_matrix"], strict=True):
                for p, q in zip(pm, qm, strict=True):
                    if p is not None:
                        ps.append(p)
                        qs.append(q)
            if row["peak_phase_histogram"] is not None:
                hist = np.asarray(row["peak_phase_histogram"])
                nz = hist > 0
                expected = float(np.sum(hist[nz] * np.log(hist[nz] * len(hist))) / np.log(len(hist)))
                assert abs(expected - row["peak_mi"]) < 1e-12
        assert valid > 0 and len(ps) == tested
        if ps:
            np.testing.assert_allclose(qs, false_discovery_control(ps), rtol=1e-13, atol=1e-15)
        checks.update(valid_cells=valid, tested_cells=tested, significant_cells=significant,
                      independent_peak_mi_and_bh=True)
    else:
        states = result["states"]
        rows = result["windows" if module.startswith("dynamic") else "bins"]
        counts = [sum(row["state_id"] == state["state_id"] for row in rows) for state in states]
        valid = sum(row["available"] for row in rows)
        assert sum(counts) == valid > 0
        assert abs(sum(state["occupancy"] for state in states) - 1.0) < 1e-12
        assert all(row["state_id"] is None for row in rows if not row["available"])
        assert all(row["start_s"] <= row["center_s"] <= row["end_s"] for row in rows)
        if module.startswith("dynamic"):
            for state in states:
                matrix = np.asarray(state["mean_matrix"])
                assert np.isfinite(matrix).all() and np.all((matrix >= 0) & (matrix <= 1))
                np.testing.assert_allclose(matrix, matrix.T, rtol=0, atol=1e-12)
        keys = ["transition_matrix"] if module != "hmm" else ["learned_transition_matrix", "empirical_transition_matrix"]
        for key in keys:
            for row in result[key]:
                probabilities = row["probabilities"]
                if probabilities is not None:
                    assert abs(sum(probabilities) - 1.0) < 1e-12
                    assert all(0 <= p <= 1 for p in probabilities)
        if module == "hmm":
            assert result["convergence"]["converged"]
            checks["convergence"] = result["convergence"]
        checks.update(valid_rows=valid, total_rows=len(rows), coverage=result["coverage_ratio"],
                      occupancy=[state["occupancy"] for state in states],
                      stability=result["stability"], state_accounting=True)
    return checks


def execute(source: Path, output: Path):
    os.environ["BRAIN_STORAGE_ROOT"] = str(output / "isolated-storage")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import connectivity, entropy, envelope_cap, gaussian_hmm, microstates, pac, preprocessing
    from app.core.api_contract import RequestContextMiddleware
    from app.api.domain_errors import ica_review_exception_handler
    from app.scientific.contracts.artifact_removal import IcaReviewError
    from app.scientific.primitives.source_localization_gate import inspect_offline_source_model_assets
    from app.services.analysis.dynamic_connectivity_service import DynamicConnectivityService
    from app.services.analysis.entropy_service import EntropyService
    from app.services.analysis.envelope_cap_service import EnvelopeCapService
    from app.services.analysis.gaussian_hmm_service import GaussianHmmService
    from app.services.analysis.connectivity_service import ConnectivityService
    from app.services.analysis.microstates_service import MicrostatesService
    from app.services.analysis.pac_service import PacService
    from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
    from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
    from app.services.recordings.recordings import RecordingService
    from app.services.workspace.audit import AuditService

    before = {path.name: digest(path) for path in source.iterdir() if path.is_file()}
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    profile = json.loads(manifest["HardwareConfiguration"]["montage_configuration_snapshot_json"])
    average = copy.deepcopy(profile)
    labels = [row["PositiveLabel"] for row in sorted(profile["DerivedChannels"], key=lambda row: row["DisplayOrder"])]
    assert len(set(labels)) == len(labels)
    average.update(Id="research-validation-average", Name="Research validation average", Revision=1,
                   AverageReferenceLabels=labels)
    for row in average["DerivedChannels"]:
        row.update(Name=f"{row['PositiveLabel']}-AVG", NegativeKind=2, NegativeLabels=labels)
    recordings = RecordingService(output / "isolated-storage" / "recordings", output / "catalog.sqlite3")
    recording = recordings.register_wpf_recording(str(source), signal_mode="acquisition_montage",
                                                  analysis_montage_profiles=[average])
    import numpy as np
    projected = {}
    for reference in ("REF", "AVG"):
        montage = next(row for row in recording.montage_catalogue if row["is_acquisition_default"] == (reference == "REF"))
        with recordings.open_access_session(recording, analysis_montage_id=montage["id"]) as session:
            assert list(session.channel_names) == [f"{label}-{reference}" for label in labels]
            projected[reference] = session.read_samples(0, session.sample_count).values_v
            assert projected[reference].dtype == np.float64 and np.isfinite(projected[reference]).all()
    reference_expected = projected["REF"] - projected["REF"].mean(axis=1, keepdims=True)
    projection_tolerance = 2 * np.finfo(np.float64).eps * len(labels) * float(np.abs(projected["REF"]).max())
    np.testing.assert_allclose(projected["AVG"], reference_expected, rtol=0, atol=projection_tolerance)
    prep = OfflineScientificPreprocessingService.for_recordings(recordings)
    coordinator = ScientificComputeCoordinator(max_active=2)
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    app.add_exception_handler(IcaReviewError, ica_review_exception_handler)
    app.state.recording_service = recordings
    app.state.offline_scientific_preprocessing_service = prep
    app.state.audit_service = AuditService(recordings.database_path)
    app.state.entropy_service = EntropyService(recordings, prep)
    app.state.connectivity_service = ConnectivityService(recordings, prep)
    app.state.microstates_service = MicrostatesService(recordings, prep)
    app.state.pac_service = PacService(recordings, prep, compute_coordinator=coordinator)
    app.state.dynamic_connectivity_service = DynamicConnectivityService(recordings, prep, compute_coordinator=coordinator)
    app.state.envelope_cap_service = EnvelopeCapService(recordings, prep, compute_coordinator=coordinator)
    app.state.gaussian_hmm_service = GaussianHmmService(recordings, prep, compute_coordinator=coordinator)
    for api in (preprocessing, entropy, pac, connectivity, microstates, envelope_cap, gaussian_hmm):
        app.include_router(api.router)
    report = dict(environment=dict(python=platform.python_version(), libraries={name: version(name) for name in
                  ("numpy", "scipy", "mne", "scikit-learn", "antropy", "mne-icalabel", "onnxruntime", "hmmlearn")}),
                  recording=asdict(recording), source_hashes=before, scenarios=[],
                  scope="backend HTTP replay; no interactive WPF/frozen-build acceptance",
                  average_reference="test snapshot using all 21 acquisition outputs; not a UI switch",
                  source_localization=inspect_offline_source_model_assets(),
                  reference_projection_verified=True,
                  reference_projection_error_v=float(np.abs(projected["AVG"] - reference_expected).max()),
                  reference_projection_roundoff_bound_v=projection_tolerance,
                  preprocessing_baseline="1-50 Hz with 50 Hz notch; enhanced rejection/removal disabled")
    save(output / "report.json", report)
    client = TestClient(app, raise_server_exceptions=False)

    def request_case(name, method, route, *, payload=None, params=None, module=None, expect_rejection=False,
                     unavailable_codes=()):
        expected = 409 if expect_rejection else 200
        print(f"START {name}", flush=True)
        started = perf_counter()
        row = dict(name=name, request=payload or params, route=route, expected_http=expected)
        try:
            response = client.request(method, f"/api/recordings/{recording.id}/{route}", json=payload, params=params)
            try:
                value = response.json()
            except ValueError:
                value = dict(text=response.text)
            row.update(elapsed_s=round(perf_counter() - started, 3), http_status=response.status_code,
                       passed=response.status_code == expected and not expect_rejection)
            row["outcome"] = "failed"
            if response.status_code == 409 and value.get("code") in unavailable_codes:
                outcome = ("model_capacity_unavailable" if value["code"] == "INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE"
                           else "quality_unavailable")
                row.update(passed=True, outcome=outcome, unavailable_code=value["code"])
            save(output / f"{name}.json", value)
            if row["passed"] and module and response.status_code == 200:
                row["checks"] = verify(module, value)
                row["outcome"] = "computed"
            elif row["passed"] and response.status_code == 200:
                row["outcome"] = "http_success"
            if not row["passed"]:
                row["error"] = value
        except Exception:
            value = None
            row.update(elapsed_s=round(perf_counter() - started, 3), passed=False,
                       outcome="failed", exception=traceback.format_exc())
        report["scenarios"].append(row)
        save(output / "report.json", report)
        print(f"END {name} passed={row['passed']} http={row.get('http_status')} seconds={row['elapsed_s']}", flush=True)
        return value if row["passed"] else None

    try:
        for reference in ("REF", "AVG"):
            montage = next(row for row in recording.montage_catalogue if row["is_acquisition_default"] == (reference == "REF"))
            common = dict(montage_id=montage["id"], low_hz=1.0, high_hz=50.0, notch_hz=50.0)
            baselines = {}
            inspection = request_case(f"{reference}-artifact-inspection", "GET", "preprocessing/artifact-segments",
                         params=dict(common, duration_s=recording.duration_s))
            inspected = request_case(f"{reference}-ica-inspect", "GET", "preprocessing/ica-components", params=common)
            ica_preprocessing = None
            if inspected and inspected.get("can_apply_to_continuous"):
                fp = inspected["ica_fit_fingerprint"]
                # Explicitly simulated decision in an isolated validation catalog.
                chosen = inspected["recommended_exclude_components"]
                decision = request_case(f"{reference}-ica-simulated-decision", "POST", "preprocessing/ica-review-decision",
                                        payload=dict(ica_fit_fingerprint=fp, user_excluded_components=chosen))
                request_case(f"{reference}-ica-decision-reopen", "GET", "preprocessing/ica-review-decision",
                             params=dict(ica_fit_fingerprint=fp))
                if decision:
                    ica_preprocessing = dict(artifact_removal=dict(method="ica_infomax", ica_fit_fingerprint=fp,
                                                                  ica_exclude_components=chosen))
                    request_case(f"{reference}-ica-preview", "POST", "preprocessing/preview-window",
                                 payload=dict(common, start_s=0, window_s=120, preprocessing=ica_preprocessing))
            scenarios = [("baseline", {}), ("reject", dict(artifact_rejection=dict(policy="reject")))]
            if reference == "AVG" and ica_preprocessing:
                scenarios.append(("ica", ica_preprocessing))
            for mode, settings in scenarios:
                base = dict(common, preprocessing=settings)
                name = f"{reference}-{mode}"
                for metric in ("wpli", "coherence", "plv"):
                    reject = bool(mode == "reject" and inspection and baselines.get(metric)
                                  and static_rejection_expected(inspection, baselines[metric]))
                    matrix = request_case(f"{name}-static-{metric}", "POST", "connectivity/window",
                                 module="static_connectivity",
                                 expect_rejection=reject,
                                 unavailable_codes=("REJECTED_ARTIFACT_INTERVAL",) if reject else (),
                                 payload=dict(base, start_s=0, window_s=recording.duration_s,
                                              metric=metric, band="alpha"))
                    if mode == "baseline":
                        baselines[metric] = matrix
                request_case(f"{name}-microstates", "POST", "microstates/analyze", module="microstates",
                             payload=dict(base, start_s=0, window_s=recording.duration_s,
                                          n_clusters=4, bandpass="2-20"))
                request_case(f"{name}-entropy", "POST", "entropy/analyze", module="entropy",
                             payload=dict(base, start_s=0, window_s=recording.duration_s))
                request_case(f"{name}-pac", "POST", "pac/analyze", module="pac",
                             payload=dict(base, start_s=0, window_s=recording.duration_s,
                                          phase_freqs_hz=[4, 6, 8], amp_freqs_hz=[20, 28, 36], n_surrogates=200))
                for metric in ("wpli", "plv", "coherence"):
                    request_case(f"{name}-dynamic-{metric}", "POST", "connectivity/states", module=f"dynamic-{metric}",
                                 unavailable_codes=("INSUFFICIENT_VALID_WINDOWS",) if mode == "reject" else (),
                                 payload=dict(base, start_s=0, end_s=recording.duration_s, metric=metric))
                request_case(f"{name}-cap", "POST", "envelope-cap/analyze", module="cap",
                             unavailable_codes=("INSUFFICIENT_VALID_BINS",) if mode == "reject" else (),
                             payload=dict(base, start_s=0, end_s=recording.duration_s))
                request_case(f"{name}-hmm", "POST", "gaussian-hmm/analyze", module="hmm",
                             unavailable_codes=("RUN_TOO_SHORT_FOR_HMM",) if mode == "reject" else (),
                             payload=dict(base, start_s=0, end_s=recording.duration_s))
            if reference == "AVG":
                for covariance in ("diag", "spherical", "full"):
                    request_case(f"AVG-raw-hmm-{covariance}", "POST", "gaussian-hmm/analyze", module="hmm",
                                 unavailable_codes=("INSUFFICIENT_OBSERVATIONS_FOR_COVARIANCE",) if covariance == "full" else (),
                                 payload=dict(common, end_s=recording.duration_s, standardize_mode="raw_uv",
                                              covariance_type=covariance, compute_candidate_k=False))
                request_case("AVG-raw-hmm-full-k2", "POST", "gaussian-hmm/analyze", module="hmm",
                             payload=dict(common, end_s=recording.duration_s, standardize_mode="raw_uv",
                                          covariance_type="full", state_count=2, compute_candidate_k=False))
                request_case("AVG-gfp-cap", "POST", "envelope-cap/analyze", module="cap",
                             payload=dict(common, end_s=recording.duration_s, frame_selection_mode="gfp_quantile"))
    finally:
        report["source_unchanged"] = before == {path.name: digest(path) for path in source.iterdir() if path.is_file()}
        report["compute_resources"] = coordinator.snapshot()
        report["passed_count"] = sum(row["passed"] for row in report["scenarios"])
        report["failed_count"] = sum(not row["passed"] for row in report["scenarios"])
        report["computed_count"] = sum(row.get("outcome") == "computed" and row["passed"] for row in report["scenarios"])
        report["quality_unavailable_count"] = sum(row.get("outcome") == "quality_unavailable" for row in report["scenarios"])
        report["model_capacity_unavailable_count"] = sum(row.get("outcome") == "model_capacity_unavailable" for row in report["scenarios"])
        save(output / "report.json", report)
        coordinator.close()
        client.close()
        prep.clear_caches()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    logging.basicConfig(level=logging.WARNING)
    report = execute(args.recording.resolve(), args.output.resolve())
    print(json.dumps({key: report[key] for key in ("passed_count", "failed_count", "source_unchanged")}))
    return int(report["failed_count"] > 0 or not report["source_unchanged"])


if __name__ == "__main__":
    raise SystemExit(main())
