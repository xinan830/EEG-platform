"""A single sample-defined outer interval, independent of the playback grid."""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel

from app.algorithm_runtime.errors import DynamicWindowCursorInvalidError
from app.algorithm_runtime.on_demand import DynamicSessionIdentity, DynamicWindowPlan
from app.models.analysis_config import AnalysisTimeRange
from app.scientific.contracts.types import SampleRange


class ExactSelection(BaseModel):
    mode: Literal["exact"]
    algorithm_id: Literal["psd", "rbp", "stft"]
    time: AnalysisTimeRange


@dataclass(frozen=True)
class ExactSpectralInterval:
    samples: SampleRange
    start_s: float
    end_s: float

    @classmethod
    def resolve(cls, raw: dict[str, Any], *, sfreq: float, duration_s: float,
                cursor_sample: int, minimum_s: float) -> "ExactSpectralInterval":
        if {"dynamic_window_s", "window_s", "refresh_step_s", "step_s"} & raw.keys():
            raise ValueError("精确区间由 time 指定，不能同时指定动态窗口或刷新步长。")
        time = ExactSelection.model_validate(raw).time
        samples = SampleRange.from_seconds(time.start_s, time.end_s, sfreq)
        if time.end_s > duration_s or samples.end_sample > round(duration_s * sfreq):
            raise ValueError("精确区间超出录音范围。")
        if samples.length < round(minimum_s * sfreq):
            raise ValueError(f"精确区间至少需要 {minimum_s:g} 秒。")
        if samples.end_sample != cursor_sample:
            raise DynamicWindowCursorInvalidError("精确区间请求游标必须与区间结束采样点一致。")
        return cls(samples, *samples.seconds(sfreq))

    def execution_config(self, raw: dict[str, Any]) -> dict[str, Any]:
        # Only the existing single-frame executor needs a runtime width.
        return {**raw, "mode": "dynamic", "dynamic_window_s": self.end_s - self.start_s}

    def record(self, config: dict[str, Any], window: dict[str, Any]) -> None:
        # Queue recovery re-submits config. Never persist a synthetic sliding schedule.
        config["mode"] = "exact"
        config.pop("dynamic_window_s")
        config.pop("refresh_step_s")
        window.update(mode="exact", alignment="range", refresh_step_s=None,
                      dynamic_window_s=None, interval_samples=self.samples.as_dict())

    def plan(self, identity: DynamicSessionIdentity) -> DynamicWindowPlan:
        return DynamicWindowPlan(
            session_identity=identity, cursor_sample=self.samples.end_sample, cursor_s=self.end_s,
            start_sample=self.samples.start_sample, end_sample=self.samples.end_sample,
            start_s=self.start_s, end_s=self.end_s,
        )
