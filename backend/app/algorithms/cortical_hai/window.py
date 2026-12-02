"""Cursor execution delegates to the same static frame as a full run."""

from app.algorithm_runtime.on_demand import DynamicWindowResult
from app.algorithm_runtime.on_demand_planning import plan_policy_window
from .config import CorticalHaiConfig


class CorticalHaiWindowCapability:
    window_policy_version = "cortical-hai-window-v1"

    def can_execute_window(self, config) -> bool:
        return isinstance(config, CorticalHaiConfig) and config.mode == "dynamic"

    def plan_window(self, inputs, config, cursor_sample, session_identity):
        if not self.can_execute_window(config):
            raise ValueError("CORTICAL_HAI_DYNAMIC_REQUIRED")
        return plan_policy_window(inputs, config, cursor_sample, session_identity, self.manifest.dynamic_policy)

    def execute_window(self, inputs, config, plan, identity, check_cancelled=None) -> DynamicWindowResult:
        if check_cancelled:
            check_cancelled()
        if plan.state != "planned":
            return DynamicWindowResult(
                identity=identity, state="insufficient_data", output_kind="algorithm_group",
                quality="insufficient_data", failure={"code": "CORTICAL_HAI_INSUFFICIENT_DATA", "message": plan.reason},
            )
        result = self.execute_static(inputs, config.model_copy(update={"start_s": plan.start_s, "end_s": plan.end_s}))
        if check_cancelled:
            check_cancelled()
        return DynamicWindowResult(
            identity=identity, state="rejected" if result.failure else "ready", output_kind=result.output_kind,
            axes=result.axes, axis_units=result.axis_units, arrays=result.arrays, array_units=result.array_units,
            quality=result.quality, failure=result.failure.model_dump() if result.failure else None,
            evidence=result.evidence, provenance={
                "scientific_pipeline": result.evidence["extensions"]["scientific_pipeline"],
                "preprocessing_scope": "whole_recording_before_window_slice", "analysis_state": "Complete",
            },
        )
