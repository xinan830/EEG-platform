"""Module-owned explicit outputs for the three stateful reference metrics."""

from app.algorithm_runtime.contracts import AlgorithmManifest, CapabilityEvidenceStatus, DynamicAnalysisPolicy, SignalRequirements
from app.algorithms.capabilities import declared_output_contract, official_result_graph
from app.algorithms.cortical_hai.manifest import NO_REUSE

ACCEPTED = CapabilityEvidenceStatus(implementation="implemented", validation="validated",
    evidence=["backend/tests/test_individualized_stateful.py", "backend/tests/test_individualized_integration.py",
              "docs/algorithms/eeg-process-phase2-verification-20261202.md"])


METRIC_FIELDS = {
    "meditation_feedback": ("relaxation", "spatial_distribution", "rhythm_stability", "composite_meditation"),
    "brainbeat_individualized": ("brainbeat", "brainbeat_flat"),
    "fatigue_index": ("Fz", "Pz", "Oz"),
}
LABELS = {"meditation_feedback": "冥想反馈", "brainbeat_individualized": "个体化脑负荷", "fatigue_index": "疲劳度比"}
VERSIONS = {
    "meditation_feedback": ("official-meditation-feedback-v1", "meditation-feedback-runtime-v1"),
    "brainbeat_individualized": ("official-brainbeat-individualized-v3-raw-and-flat-ema", "brainbeat-individualized-runtime-v4"),
    "fatigue_index": ("official-fatigue-index-v1", "fatigue-index-runtime-v1"),
}


def metric_manifest(algorithm_id: str) -> AlgorithmManifest:
    fields = METRIC_FIELDS[algorithm_id]
    unit = "score_0_100" if algorithm_id == "meditation_feedback" else "ratio"
    shapes = {"time_s": ["window"], **{name: [1] for name in fields}}
    scientific, implementation = VERSIONS[algorithm_id]
    manifest = AlgorithmManifest(
        algorithm_id=algorithm_id, display_name_zh=LABELS[algorithm_id], abbreviation=LABELS[algorithm_id],
        purpose_zh="共享后枕 IAPF 锁定与确定性逐帧状态；锁前先验不作为科学值。",
        scientific_version=scientific, implementation_identity=implementation, is_current_version=True,
        supported_modes=["static", "dynamic"], required_channel_roles=["Fz", "Pz", "Oz"],
        dynamic_policy=DynamicAnalysisPolicy(minimum_window_s=4., window_options_s=[4.], default_window_s=4.,
                                            refresh_step_s=1., refresh_step_options_s=[1.], allow_warmup=False),
        signal_requirements=SignalRequirements(input_roles=["channel"], representation="mixed", source_shape="channel_set",
                                              preprocessing_scope="fixed_continuous_before_slice", supports_artifact_removal=True),
        dynamic_capabilities={"full": ACCEPTED, "on_demand": ACCEPTED, "combined_preview_background_full": ACCEPTED,
                              "full_result_to_preview": NO_REUSE, "on_demand_result_to_full": NO_REUSE},
        output_schema={"window_output_kind": "algorithm_group", "window_axes": [{"name": "time_s", "unit": "s"}],
                       "static_shapes": {**shapes, "time_s": [1]}, "window_shapes": shapes,
                       "fields": [{"name": "time_s", "unit": "s", "meaning": "窗口末端文件时间"},
                                  *[{"name": name, "unit": unit, "meaning": name} for name in fields]]},
        definition_persistence={"name": LABELS[algorithm_id], "version": "3.0.0" if algorithm_id == "brainbeat_individualized" else "1.0.0",
                                "graph": official_result_graph(list(fields)), "definition_metadata":
                                    {"state_schema": "individualized-state-v1", "canonical_grid": "4s/1s",
                                     "iapf_lock": "three_qualified_30s_5s_median", "welch": "2s_hann_50_percent",
                                     "integration": "inclusive_bins_trapezoid"},
                                "inputs": {"signals": {"type": "EEG", "unit": "V"}},
                                "outputs": {name: {"type": "Scalar", "unit": unit} for name in fields},
                                "references": ["docs/algorithms/standalone-eeg-processing-contract.md"]},
        execution_kind="official_composite_run_adapter",
    )
    manifest.output_contract = declared_output_contract(manifest, static_result_type="structured", dynamic_result_type="structured_series",
                                                        evidence_fields=["scientific_pipeline", "individualized_state"])
    return manifest
