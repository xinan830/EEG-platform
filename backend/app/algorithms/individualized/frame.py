"""One stateful frame, with dependency commitment before any metric update."""

import numpy as np

from app.scientific.individualized_state import IndividualizedMetricState
from .manifest import METRIC_FIELDS
from .metrics import MetricFrame, brainbeat, fatigue, meditation
from .spectrum import short_spectra


def compute_frame(algorithm_id: str, source, state: IndividualizedMetricState) -> tuple[MetricFrame, dict]:
    lock = state.iapf.evidence(source.end_sample)
    if not lock["iapf_locked"]:
        frame = MetricFrame({name: None for name in METRIC_FIELDS[algorithm_id]},
                            {name: "iapf_provisional" for name in METRIC_FIELDS[algorithm_id]}, {})
    else:
        spectra = short_spectra(source, amplitude_gate=algorithm_id == "brainbeat_individualized")
        calculator = {"meditation_feedback": meditation, "brainbeat_individualized": brainbeat, "fatigue_index": fatigue}[algorithm_id]
        frame = calculator(spectra, state, lock["iapf_hz"])
        frame.diagnostics["source_reasons"] = spectra.reasons
    state.processed_endpoint = source.end_sample
    evidence = {"source_quality": {"series_states": frame.states}, "extensions": {
        "scientific_pipeline": {**source.evidence, "algorithm_spectrum": {
            "read_range_hz": [1., 30.], "welch_segment_s": 2., "welch_overlap": .5,
            "integration": "inclusive_bins_trapezoid", "fit_range_hz":
                [3., 30.] if algorithm_id == "brainbeat_individualized" else None}},
        "individualized_state": {**lock, "generation": state.generation, "discontinuities": state.discontinuities,
                                  "origin_sample": state.origin_sample, "states": frame.states,
                                  "diagnostics": frame.diagnostics, "state_schema": state.schema_version}},
        "calculation_trace": {"cross_window_state": True, "iapf_dependency_committed_first": True}}
    return frame, evidence


def frame_arrays(frame: MetricFrame) -> dict[str, np.ndarray]:
    return {name: np.asarray([np.nan if value is None else value], dtype=np.float64) for name, value in frame.values.items()}


def frame_quality(frame: MetricFrame) -> str:
    ready = sum(value is not None for value in frame.values.values())
    if ready == len(frame.values):
        return "clean"
    if ready:
        return "partial"
    return "insufficient_data" if any(value in ("warmup", "iapf_provisional") for value in frame.states.values()) else "unavailable"
