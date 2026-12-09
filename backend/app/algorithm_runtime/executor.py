"""Generic runtime dispatch; algorithm-specific science stays in modules."""

from __future__ import annotations

from typing import Any

import numpy as np

from .contracts import (
    AlgorithmEvidence,
    AlgorithmModule,
    AlgorithmResult,
    AlgorithmSeriesResult,
    AlgorithmStructuredResult,
    AlgorithmStructuredSeriesResult,
)
from .errors import UnsupportedAlgorithmModeError
from .execution_control import ExecutionControl
from .evidence import with_sample_coordinate
from .result_validation import validate_algorithm_result

_EVIDENCE_KEYS = frozenset({"source_quality", "spectral_evidence", "calculation_trace", "extensions"})


def _normalize_window_evidence(
    evidence: dict[str, Any], start_s: float, end_s: float, sfreq_hz: float,
) -> dict[str, Any]:
    ev = _normalize_numpy_values(
        with_sample_coordinate(evidence, {"start_s": start_s, "end_s": end_s}, sfreq_hz)
    )
    if (
        not isinstance(ev, dict)
        or not ev.keys() <= _EVIDENCE_KEYS
        or any(not isinstance(v, dict) for v in ev.values())
        or any(not isinstance(v, dict) for v in ev.get("extensions", {}).values())
    ):
        return AlgorithmEvidence.model_validate(ev).model_dump(mode="json")
    sq = ev.get("source_quality", {})
    if isinstance(sq.get("rejected_reasons"), tuple):
        sq = {**sq, "rejected_reasons": list(sq["rejected_reasons"])}
    return {
        "source_quality": sq,
        "spectral_evidence": ev.get("spectral_evidence", {}),
        "calculation_trace": ev.get("calculation_trace", {}),
        "extensions": ev.get("extensions", {}),
    }


def _normalize_numpy_values(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return _normalize_numpy_values(value.tolist())
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        normalized = {key: _normalize_numpy_values(item) for key, item in value.items()}
        return value if all(normalized[key] is item for key, item in value.items()) else normalized
    if isinstance(value, (list, tuple)):
        normalized = [_normalize_numpy_values(item) for item in value]
        return value if all(new is old for new, old in zip(normalized, value)) else normalized
    return value


class AlgorithmRuntime:
    def __init__(self, registry) -> None:
        self.registry = registry

    def execute(
        self,
        *,
        algorithm_id: str,
        recording: Any,
        config: dict[str, Any],
        scientific_version: str | None = None,
        execution_context: ExecutionControl | None = None,
    ) -> AlgorithmResult | AlgorithmSeriesResult | AlgorithmStructuredResult | AlgorithmStructuredSeriesResult:
        module: AlgorithmModule = self.registry.get(algorithm_id, scientific_version)
        return self.execute_module(module=module, recording=recording, config=config, execution_context=execution_context)

    def execute_module(
        self,
        *,
        module: AlgorithmModule,
        recording: Any,
        config: dict[str, Any],
        execution_context: ExecutionControl | None = None,
    ) -> AlgorithmResult | AlgorithmSeriesResult | AlgorithmStructuredResult | AlgorithmStructuredSeriesResult:
        """Execute a concrete module selected by a trusted catalog boundary."""
        typed_config = self.validate_config(module=module, config=config)
        self.validate_parameter_schema(module=module, config=typed_config)
        inputs = module.resolve_inputs(recording, typed_config)
        inputs.execution_context = execution_context
        if typed_config.mode == "static":
            result = module.execute_static(inputs, typed_config)
            validate_algorithm_result(result, module.manifest, "static", module.requested_channels(typed_config))
            result.evidence = self._with_sample_coordinate(
                result.evidence, result.actual_range, inputs.sfreq_hz,
            )
            result.evidence = AlgorithmEvidence.model_validate(result.evidence).model_dump(mode="json")
            return result
        result = module.execute_dynamic(inputs, typed_config)
        if isinstance(result, AlgorithmStructuredSeriesResult):
            validate_algorithm_result(result, module.manifest, "dynamic", module.requested_channels(typed_config))
            result.evidence = AlgorithmEvidence.model_validate(
                self._with_sample_coordinate(result.evidence, result.actual_range, inputs.sfreq_hz)
            ).model_dump(mode="json")
            for window in result.windows:
                window.evidence = _normalize_window_evidence(
                    window.evidence, window.start_s, window.end_s, inputs.sfreq_hz,
                )
            return result
        validate_algorithm_result(result, module.manifest, "dynamic", module.requested_channels(typed_config))
        point_evidence = []
        for index, item in enumerate(result.point_evidence):
            win = result.windows[index] if index < len(result.windows) else None
            if isinstance(win, dict) and "start_s" in win and "end_s" in win:
                point_evidence.append(_normalize_window_evidence(item, win["start_s"], win["end_s"], inputs.sfreq_hz))
            else:
                point_evidence.append(AlgorithmEvidence.model_validate(
                    self._with_sample_coordinate(item, win, inputs.sfreq_hz)
                ).model_dump(mode="json"))
        result.point_evidence = point_evidence
        return result

    @staticmethod
    def _with_sample_coordinate(
        evidence: dict[str, Any], time_range: dict[str, float] | None, sfreq_hz: float,
    ) -> dict[str, Any]:
        """Attach the canonical scientific coordinate without changing display seconds."""
        return with_sample_coordinate(evidence, time_range, sfreq_hz)

    @staticmethod
    def validate_config(*, module: AlgorithmModule, config: dict[str, Any]):
        """Validate module-owned duration policy before work is queued or run."""
        typed_config = module.config_model.model_validate(config)
        if typed_config.mode not in module.manifest.supported_modes:
            raise UnsupportedAlgorithmModeError(
                f"algorithm {module.manifest.algorithm_id!r} does not support mode {typed_config.mode!r}",
                detail={"algorithm_id": module.manifest.algorithm_id, "mode": typed_config.mode},
            )
        if typed_config.mode == "static":
            return typed_config
        policy = module.manifest.dynamic_policy
        if typed_config.window_s not in policy.window_options_s:
            raise ValueError(
                f"{module.manifest.display_name_zh}动态分析窗口仅支持 "
                f"{', '.join(f'{value:g}' for value in policy.window_options_s)} 秒"
            )
        if typed_config.step_s not in policy.refresh_step_options_s:
            raise ValueError(
                f"{module.manifest.display_name_zh}动态分析刷新步长仅支持 "
                f"{', '.join(f'{value:g}' for value in policy.refresh_step_options_s)} 秒"
            )
        return typed_config

    @staticmethod
    def validate_parameter_schema(*, module: AlgorithmModule, config: Any) -> None:
        values = config.model_dump(exclude_none=True)
        for parameter in module.parameter_schema().parameters:
            if parameter.key in values:
                try:
                    parameter.validate_value(values[parameter.key])
                except ValueError as exc:
                    raise ValueError(str(exc)) from exc
