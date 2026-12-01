"""Non-identifying WPF source fixture using the real reader and API stack."""

import hashlib
import json
import struct
from pathlib import Path

import numpy as np
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.api.analysis_windows import router as windows_router
from app.api.results import router as results_router
from app.api.runs import router as runs_router
from app.bootstrap import build_builtin_registry
from app.core.api_contract import RequestContextMiddleware, validation_exception_handler
from app.services.workspace.audit import AuditService
from app.services.analysis.windows.on_demand_dynamic import DynamicWindowService
from app.services.recordings.recordings import RecordingService
from app.services.analysis.results.results import ResultService
from app.services.analysis.runs.run_queue import PersistentRunQueue
from app.services.workspace.validations import ValidationService
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator


def write_recording(root: Path, *, first_counter: int = 700, gap: bool = False,
                    rejected: bool = False, duration_s: float = 22.35,
                    labels: list[str] | None = None,
                    montage_pairs: list[tuple[str, str]] | None = None,
                    realistic_alpha: bool = False) -> None:
    root.mkdir()
    if montage_pairs is not None:
        labels = labels or ["Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8", "T3", "C3", "Cz",
                            "C4", "T4", "M1", "T5", "P3", "Pz", "P4", "T6", "M2", "O1", "O2"]
    labels = labels or ["F3", "F7"]
    snapshot = {"DeviceSignature": "synthetic-layout",
                "HardwareReferenceElectrodeLocation": "REF", "HardwareGroundElectrodeLocation": "GND",
                "Channels": [{"NativeChannelIndex": i, "ElectrodeLabel": name, "ExpectedKind": 1}
                             for i, name in enumerate(labels)]}
    montage = {"Id": "synthetic-montage", "DeviceSignature": "synthetic-layout",
               "ChannelConfigurationSnapshot": snapshot, "AverageReferenceLabels": labels,
               "DerivedChannels": ([{"Name": f"{positive}-{negative}", "PositiveLabel": positive,
                                     "NegativeKind": 1, "NegativeLabels": [negative], "DisplayOrder": i}
                                    for i, (positive, negative) in enumerate(montage_pairs)]
                                   if montage_pairs is not None else
                                   [{"Name": f"{name}-REF", "PositiveLabel": name, "NegativeKind": 0,
                                     "NegativeLabels": [], "DisplayOrder": i} for i, name in enumerate(labels)])}
    sfreq = 200
    count = int(round(duration_s * sfreq))
    t = np.arange(count) / sfreq
    if realistic_alpha:
        rng = np.random.default_rng(42)
        frequencies = np.fft.rfftfreq(count, 1.0 / sfreq)
        log_power = -1.5 * np.log10(np.maximum(frequencies, 1.0))
        log_power += 1.2 * np.exp(-0.5 * ((frequencies - 10.0) / 0.7) ** 2)
        eeg = []
        for index in range(len(labels)):
            phases = rng.uniform(0.0, 2.0 * np.pi, len(frequencies))
            coeffs = np.sqrt(10.0 ** log_power) * np.exp(1j * phases)
            coeffs[0] = 0.0
            sig = np.fft.irfft(coeffs, n=count)
            eeg.append(sig / np.std(sig) * 25e-6)
    elif montage_pairs is None:
        eeg = [20e-6 * np.sin(2 * np.pi * 10 * t) + 2e-6 * np.sin(2 * np.pi * 6 * t),
               5e-6 * np.sin(2 * np.pi * 6 * t)]
    else:
        eeg = [(5 + index) * 1e-6 * np.sin(2 * np.pi * (5 + index % 20) * t)
               for index in range(len(labels))]
    signals = np.column_stack([*eeg, first_counter + np.arange(count)])
    if rejected:
        if realistic_alpha:
            signals[:, :len(labels)] *= 30
        else:
            signals[:, 0] *= 30
    ranges = [(0, 1800), (2000, count)] if gap else [(0, count)]
    manifest = {
        "SessionId": "11111111-1111-1111-1111-111111111111",
        "PayloadFormat": "sample_major_float64_v1_with_receive_utc_ticks_and_per_channel_units",
        "EegSignalUnit": "V", "DeviceId": "synthetic", "DeviceName": "synthetic",
        "SamplingRateHz": sfreq, "SampleCounterChannelIndex": len(labels),
        "RecordingStartUtc": "2026-10-01T00:00:00+00:00",
        "HardwareConfiguration": {"montage_configuration_snapshot_json": json.dumps(montage),
                                  "channel_configuration_snapshot_json": json.dumps(snapshot)},
        "Channels": [{"StreamIndex": i, "NativeChannelIndex": i, "Label": name,
                      "Kind": "Reference", "Unit": "V"} for i, name in enumerate(labels)] +
                    [{"StreamIndex": len(labels), "NativeChannelIndex": len(labels), "Label": "Counter",
                      "Kind": "SampleCounter", "Unit": "count"}],
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with (root / "samples-000001.bin").open("wb") as stream:
        for start, end in ranges:
            stream.write(struct.pack("<qiiq", first_counter + start, end - start, len(labels) + 1, 0))
            signals[start:end].astype("<f8").tofile(stream)
    (root / "recording-summary.json").write_text(json.dumps({
        "status": "completed", "effective_sample_count": sum(end - start for start, end in ranges), "sampling_rate_hz": sfreq}), encoding="utf-8")
    (root / "audit.jsonl").write_text('{"type":"completed"}\n', encoding="utf-8")


def source_hashes(root: Path) -> dict[str, str]:
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in root.iterdir() if path.is_file()}


def configure_api(tmp_path: Path, *, gap: bool = False, rejected: bool = False,
                  duration_s: float = 22.35, labels: list[str] | None = None,
                  montage_pairs: list[tuple[str, str]] | None = None,
                  realistic_alpha: bool = False):
    root = tmp_path / "recording"
    write_recording(root, gap=gap, rejected=rejected, duration_s=duration_s, labels=labels,
                    montage_pairs=montage_pairs, realistic_alpha=realistic_alpha)
    recordings = RecordingService(tmp_path / "stored", tmp_path / "catalog.sqlite3")
    recording = recordings.register_wpf_recording(str(root), signal_mode="acquisition_montage")
    compute_coordinator = ScientificComputeCoordinator()
    runs = PersistentRunQueue(
        recordings, recordings.database_path, tmp_path / "artifacts",
        compute_coordinator=compute_coordinator,
        algorithm_registry=build_builtin_registry(),
    )
    windows = DynamicWindowService(
        recordings, build_builtin_registry(), recordings.database_path, tmp_path / "artifacts",
        compute_coordinator=compute_coordinator,
    )
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.state.dynamic_window_service = windows
    app.state.run_service = runs
    app.state.audit_service = AuditService(recordings.database_path)
    app.state.result_service = ResultService(runs, ValidationService(recordings.database_path))
    app.include_router(windows_router)
    app.include_router(runs_router)
    app.include_router(results_router)
    return TestClient(app), recording, windows, runs, root


def psd_config(recording, *, channel: str = "F3-REF") -> dict:
    return {"algorithm_id": "psd", "channels": [channel], "mode": "dynamic",
            "time": {"start_s": 0, "end_s": recording.duration_s},
            "dynamic_window_s": 5, "refresh_step_s": 1, "low_hz": 1, "high_hz": 30, "notch_hz": None}
