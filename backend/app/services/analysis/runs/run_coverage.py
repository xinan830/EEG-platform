"""Verify dynamic result coverage against the scheduled sample windows."""

import math
from typing import Any

from app.algorithm_runtime.windows import build_dynamic_analysis_frames
from app.models.official_algorithm_run import OfficialAlgorithmRunConfig
from app.models.run import AnalysisRun
from app.scientific.contracts.types import SampleRange
from app.services.analysis.runs.run_execution_context import RunExecutionContext


class FullCoverageError(ValueError):
    """Raised when a dynamic full Run did not produce a complete window set."""

    def __init__(self, details: dict[str, Any]):
        self.details = details
        super().__init__(details.get("message", "完整动态分析窗口覆盖不完整"))


def validate_full_coverage(
    registry,
    run: AnalysisRun,
    recording: Any,
    resolved: dict[str, Any],
    result: dict[str, Any],
    execution_context: RunExecutionContext,
    total: int | None,
) -> tuple[dict[str, Any] | None, list[dict[str, object]] | None]:
    """Gate dynamic completion on an explicit, indexable window contract."""
    if run.analysis_type != "official_algorithm":
        return None, None
    config = OfficialAlgorithmRunConfig.model_validate(resolved["config"])
    if config.mode != "dynamic":
        return None, None

    module = registry.get(config.algorithm_id, run.scientific_version)
    policy = module.manifest.dynamic_policy
    frames = build_dynamic_analysis_frames(
        config.time.start_s, config.time.end_s,
        duration_s=float(recording.duration_s), window_s=config.dynamic_window_s,
        step_s=config.refresh_step_s, minimum_window_s=policy.minimum_window_s,
        allow_warmup=policy.allow_warmup,
    )
    expected = len(frames)
    if total != expected or execution_context.completed != expected:
        raise FullCoverageError({
            "message": "动态 Run 的执行进度没有覆盖全部计划窗口。",
            "planned_windows": expected,
            "progress_total": total,
            "progress_completed": execution_context.completed,
        })

    structured = result.get("structured") if isinstance(result, dict) else None
    metric = result.get("metric") if isinstance(result, dict) else None
    entries: list[dict[str, Any]] | None = None
    if isinstance(structured, dict) and isinstance(structured.get("windows"), list):
        entries = [item for item in structured["windows"] if isinstance(item, dict)]
        range_keys = ("start_s", "end_s")
        state_key = "state"
    elif isinstance(metric, dict) and isinstance(metric.get("series"), list):
        entries = [item for item in metric["series"] if isinstance(item, dict)]
        range_keys = ("window_start_s", "window_end_s")
        state_key = "analysis_state"
    if entries is None:
        raise FullCoverageError({
            "message": "动态 Run 未返回可验证的窗口序列。",
            "planned_windows": expected,
            "result_keys": sorted(result) if isinstance(result, dict) else [],
        })
    if len(entries) != expected:
        raise FullCoverageError({
            "message": "动态 Run 返回的窗口数量与计划不一致。",
            "planned_windows": expected,
            "returned_windows": len(entries),
        })

    allowed_states = {"Complete", "Partial", "Rejected", "Unavailable"}
    window_ranges: list[dict[str, object]] = []
    sfreq = float(recording.sfreq)
    for index, (frame, entry) in enumerate(zip(frames, entries)):
        state = entry.get(state_key)
        if state not in allowed_states:
            raise FullCoverageError({
                "message": "动态 Run 包含未知窗口状态。",
                "window_index": index, "state": state,
            })
        try:
            start_s = float(entry[range_keys[0]])
            end_s = float(entry[range_keys[1]])
        except (KeyError, TypeError, ValueError) as exc:
            raise FullCoverageError({
                "message": "动态 Run 窗口缺少有效的实际范围。",
                "window_index": index,
            }) from exc
        if not (math.isclose(start_s, frame.window_start_s, rel_tol=0.0, abs_tol=1e-9) and
                math.isclose(end_s, frame.window_end_s, rel_tol=0.0, abs_tol=1e-9)):
            raise FullCoverageError({
                "message": "动态 Run 窗口范围与计划不一致。",
                "window_index": index,
                "planned": {"start_s": frame.window_start_s, "end_s": frame.window_end_s},
                "returned": {"start_s": start_s, "end_s": end_s},
            })
        if state in {"Rejected", "Unavailable"} and not entry.get("failure"):
            raise FullCoverageError({
                "message": "拒绝或不可用窗口缺少结构化原因。",
                "window_index": index, "state": state,
            })
        sample_range = SampleRange.from_seconds(start_s, end_s, sfreq)
        window_ranges.append({
            "start_sample": sample_range.start_sample,
            "end_sample": sample_range.end_sample,
            "state": state,
            "quality": entry.get("quality"),
        })
    return {
        "state": "complete",
        "planned_windows": expected,
        "terminal_windows": len(entries),
        "rejected_windows": sum(1 for entry in entries if entry.get(state_key) == "Rejected"),
        "unavailable_windows": sum(1 for entry in entries if entry.get(state_key) == "Unavailable"),
    }, window_ranges
