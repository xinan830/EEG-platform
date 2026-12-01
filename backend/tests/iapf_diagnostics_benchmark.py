"""Reproducible cold IAPF execution/artifact and hot saved-fit benchmark.

Run with backend/.venv/Scripts/python.exe backend/tests/iapf_diagnostics_benchmark.py.
Uses seeded synthetic V/float64 EEG, real continuous filtering/Welch and storage;
never touches a production recording, database or preprocessed cache.
"""

from contextlib import contextmanager, closing
import gc
import json
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import psutil

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from app.algorithms.iapf import compute, official
from app.algorithms.iapf.runner import IapfAlgorithm
from app.algorithms.iapf.config import IapfConfig
from app.models.official_algorithm_run import OfficialAlgorithmRunConfig
from app.models.run import RunStatus
from app.persistence import connect_database
from app.services.analysis.algorithm_recording_context import _RecordingAlgorithmContext
from app.services.analysis.results.iapf_fit import read_iapf_fit
from app.services.analysis.runs.run_result_serialization import _serialize_algorithm_series
from app.services.recordings.recording_access import RecordingAccessSession, RecordingSourceIdentity
from app.services.recordings.recording_samples import ArraySampleReader
from test_official_algorithm_runs import _service, _request


@contextmanager
def measured_method(owner, name, metrics, label):
    original = getattr(owner, name)

    def timed(*args, **kwargs):
        started = time.perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            metrics[label] = metrics.get(label, 0) + time.perf_counter() - started
            metrics[label + "_calls"] = metrics.get(label + "_calls", 0) + 1

    with patch.object(owner, name, timed):
        yield


def signal(duration, sfreq=250):
    count = duration * sfreq
    freq = np.fft.rfftfreq(count, 1 / sfreq)
    log_power = -1.5 * np.log10(np.maximum(freq, 1))
    log_power += .8 * np.exp(-.5 * ((freq - 10.2) / .8) ** 2)
    rng = np.random.default_rng(20261201)
    fourier = np.sqrt(10 ** log_power) * np.exp(1j * rng.uniform(0, 2 * np.pi, len(freq)))
    fourier[0] = 0
    values = np.fft.irfft(fourier, n=count)
    values = values / values.std() * 12e-6
    return np.column_stack([values * scale for scale in (1, 1.1, .9, .8, 1.2)])


def benchmark(duration):
    sfreq = 250
    values = signal(duration, sfreq)
    with tempfile.TemporaryDirectory(prefix="iapf-diagnostic-benchmark-", ignore_cleanup_errors=True) as temporary:
        service, recording_id = _service(Path(temporary), sfreq_hz=sfreq)
        with closing(connect_database(service.recordings.database_path)) as connection:
            with connection:
                connection.execute("UPDATE recordings SET duration_s=? WHERE id=?", (duration, recording_id))
        recording = service.recordings.require_recording(recording_id)

        def open_session(_recording, **_):
            reader = ArraySampleReader(values, sfreq, list(recording.channels))
            return RecordingAccessSession(RecordingSourceIdentity(recording_id, "synthetic", "seed20261201"),
                                          reader, sfreq, len(values), reader.names, (), lambda: None, serialize_reads=False)

        service.recordings.open_access_session = open_session
        request = _request(recording_id, "iapf", dynamic=True)
        request.config["time"]["end_s"] = duration
        request.config["dynamic_window_s"] = 30
        request.config["refresh_step_s"] = 5
        metrics = {}
        preprocessing = service.executor.spectral_analysis.offline_preprocessing
        import app.services.analysis.spectral_analysis as spectral_module
        process = psutil.Process()
        peak_before = process.memory_info().peak_wset
        started = time.perf_counter()
        with measured_method(preprocessing._continuous, "load", metrics, "preprocessing_s"), \
             measured_method(spectral_module, "call_spectrum_estimator", metrics, "psd_s"), \
             measured_method(official.SpectralModel, "fit", metrics, "fit_s"), \
             measured_method(service.artifacts, "write_npz", metrics, "artifact_write_s"):
            run = service.create(request)
        metrics["cold_end_to_end_s"] = time.perf_counter() - started
        assert run.status == RunStatus.COMPLETED, run.error
        count = (duration - 30) // 5 + 1
        assert len(run.result_summary["metric"]["series"]) == count
        assert metrics["fit_s_calls"] == count
        metrics["peak_working_set_bytes"] = process.memory_info().peak_wset
        metrics["peak_working_set_before_bytes"] = peak_before
        facade = SimpleNamespace(runs=SimpleNamespace(base=service, get=service.get,
            list_artifacts=service.list_artifacts, recordings=service.recordings,
            algorithm_runtime_registry=service.algorithm_runtime_registry))
        reads = []
        with patch.object(official.SpectralModel, "fit", side_effect=AssertionError("saved read refit")):
            for cursor in np.linspace(30, duration, 101):
                start = time.perf_counter()
                fit = read_iapf_fit(facade, run.run_id, cursor_s=float(cursor))
                fit.model_dump_json()
                reads.append((time.perf_counter() - start) * 1000)
        metrics["hot_read_p50_ms"], metrics["hot_read_p95_ms"] = np.percentile(reads, [50, 95]).tolist()

        config = IapfConfig(channel="Fz", mode="dynamic", start_s=0, end_s=duration, window_s=30, step_s=5)
        module = IapfAlgorithm()
        public_config = OfficialAlgorithmRunConfig.model_validate(run.config)
        original = compute.estimate_iapf
        baseline_times, diagnostic_times = [], []
        # Alternate order to avoid assigning all warm-library advantage to one mode.
        for repeat in range(4):
            for diagnostics in ([False, True] if repeat % 2 == 0 else [True, False]):
                preprocessing.prepared_cache.clear()
                context = _RecordingAlgorithmContext(service.recordings, recording,
                    spectral_analysis=service.executor.spectral_analysis)
                input_data = module.resolve_inputs(context, config)
                output_dir = f"compare-{repeat}-{diagnostics}"

                def estimate(source, **kwargs):
                    kwargs["include_diagnostics"] = diagnostics
                    return original(source, **kwargs)

                start = time.perf_counter()
                try:
                    with patch.object(compute, "estimate_iapf", estimate):
                        result = module.execute_dynamic(input_data, config)
                    _, arrays, unit = _serialize_algorithm_series(result, public_config, "IAPF")
                    ranges = [{"start_sample": round(w["start_s"] * sfreq),
                               "end_sample": round(w["end_s"] * sfreq)} for w in result.windows]
                    service.artifacts.write_npz(run.run_id, output_dir, arrays, unit, window_ranges=ranges)
                finally:
                    context.close()
                (diagnostic_times if diagnostics else baseline_times).append(time.perf_counter() - start)
        metrics["scalar_core_and_storage_s"] = baseline_times
        metrics["diagnostic_core_and_storage_s"] = diagnostic_times
        metrics["diagnostic_overhead_fraction"] = float(np.median(diagnostic_times) / np.median(baseline_times) - 1)
        metrics["duration_s"], metrics["windows"], metrics["sfreq_hz"] = duration, count, sfreq
        metrics["specparam_version"] = official.model_evidence()["specparam_version"]
        gc.collect()
        return metrics


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", type=int, choices=[180, 1800], required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    report = benchmark(arguments.duration)
    arguments.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, allow_nan=False))
