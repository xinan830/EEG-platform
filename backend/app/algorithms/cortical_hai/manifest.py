"""One official contract for cortical/HAI static, rolling and cursor execution."""

from app.algorithm_runtime.contracts import (
    AlgorithmManifest, CapabilityEvidenceStatus, DynamicAnalysisPolicy,
    DynamicStrategyCapabilities, SignalRequirements,
)
from app.algorithms.capabilities import declared_output_contract, official_result_graph
from .compute import ARRAY_UNITS


SHAPES = {"time_s": ["window"], "role_index": [3], "fit_index": [4],
          **{name: [3 if name == "hai" else 4] for name in ARRAY_UNITS}}
FIELDS = [
    {"name": "time_s", "unit": "s", "meaning": "窗口末端文件时间"},
    {"name": "role_index", "unit": "index", "meaning": "Fz/Pz/Oz 顺序"},
    {"name": "fit_index", "unit": "index", "meaning": "Fz/Pz/Oz/Pz+Oz 拟合顺序"},
    *[{"name": name, "unit": unit, "meaning": name} for name, unit in ARRAY_UNITS.items()],
]
ACCEPTED = CapabilityEvidenceStatus(implementation="implemented", validation="validated",
    evidence=["backend/tests/test_cortical_hai.py", "backend/tests/test_individualized_integration.py",
              "docs/algorithms/eeg-process-phase2-verification-20261202.md"])
NO_REUSE = CapabilityEvidenceStatus(implementation="unsupported", validation="not_applicable",
                                    reason="No exact saved-window projection/reuse has been accepted.")
MANIFEST = AlgorithmManifest(
    algorithm_id="cortical_hai", display_name_zh="皮质与快慢波", abbreviation="1/f · HAI",
    purpose_zh="Fz/Pz/Oz 的 1/f 参数与原始谱快慢波比，以及后枕共同干净时间谱拟合。",
    scientific_version="official-cortical-hai-v1", is_current_version=True,
    implementation_identity="cortical-hai-runtime-v1-shared-role-signals",
    supported_modes=["static", "dynamic"], required_channel_roles=["Fz", "Pz", "Oz"],
    dynamic_policy=DynamicAnalysisPolicy(
        minimum_window_s=30., window_options_s=[30.], default_window_s=30.,
        refresh_step_s=5., refresh_step_options_s=[5.], allow_warmup=False,
    ),
    signal_requirements=SignalRequirements(
        input_roles=["channel"], representation="mixed", source_shape="channel_set",
        preprocessing_scope="fixed_continuous_before_slice", supports_artifact_removal=True,
    ),
    dynamic_capabilities=DynamicStrategyCapabilities(
        full=ACCEPTED, on_demand=ACCEPTED, combined_preview_background_full=ACCEPTED,
        full_result_to_preview=NO_REUSE, on_demand_result_to_full=NO_REUSE,
    ),
    output_schema={
        "window_output_kind": "algorithm_group", "window_axes": [
            {"name": "time_s", "unit": "s"}, {"name": "role_index", "unit": "index"},
            {"name": "fit_index", "unit": "index"},
        ], "window_shapes": SHAPES, "static_shapes": {**SHAPES, "time_s": [1]}, "fields": FIELDS,
    },
    definition_persistence={
        "name": "Official Cortical HAI", "version": "1.0.0",
        "definition_metadata": {"roles": ["Fz", "Pz", "Oz"], "hai": "log10(P[13,25]/P[1,8])",
                                "quality": "2s_amplitude_mask_4s_minimum_clean_span_75_percent_time"},
        "graph": official_result_graph(list(ARRAY_UNITS)),
        "inputs": {"signals": {"type": "EEG", "unit": "V"}},
        "outputs": {name: {"type": "Vector", "unit": unit} for name, unit in ARRAY_UNITS.items()},
        "quality_rules": {"artifact_peak_uv": 150., "minimum_clean_time_ratio": .75},
        "references": ["docs/algorithms/standalone-eeg-processing-contract.md"],
    },
    execution_kind="official_composite_run_adapter",
)
MANIFEST.output_contract = declared_output_contract(
    MANIFEST, static_result_type="structured", dynamic_result_type="structured_series",
    evidence_fields=["scientific_pipeline", "cortical_hai"],
)
