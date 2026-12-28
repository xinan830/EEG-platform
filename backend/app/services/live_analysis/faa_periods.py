"""Bounded raw-pair ownership and background finalization for explicit FAA periods."""

from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import RLock
import logging

import numpy as np

from app.algorithms.faa import compute_faa
from app.services.live_analysis.faa_period_contracts import FaaPeriodStart, FaaPeriodFinish, FaaPeriodResult
from app.services.live_analysis.live_faa_algorithm import LiveFaaAlgorithm, LiveFaaConfig
from app.services.live_analysis.live_electrode_source import prepare_live_electrode_signals
from app.services.live_analysis.live_recording_access import LiveRecordingAccessError, LiveRecordingAccessSession, LiveSourceIdentity
from app.services.live_analysis.live_scientific_preprocessing import LiveScientificPreprocessingService
from app.services.recordings.sample_access_contract import SampleBlock

logger = logging.getLogger(__name__)


@dataclass
class _Period:
    request: FaaPeriodStart
    config: LiveFaaConfig
    result: FaaPeriodResult
    chunks: list[np.ndarray] = field(default_factory=list)
    future: Future | None = None
    finished_at: int | None = None


class FaaPeriodService:
    """One collecting period per session; completed metadata bounded to eight per session."""

    def __init__(self):
        self._periods: OrderedDict[tuple[str, str], _Period] = OrderedDict()
        self._lock = RLock()
        self._workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="faa-period")
        self._recording_ranges: dict[str, tuple[bool, int]] = {}
        self._closed = False
        self._generation = 0

    def start(self, session: LiveRecordingAccessSession, request: FaaPeriodStart) -> FaaPeriodResult:
        revision, _, _ = session.electrode_role_snapshot()
        snapshot = session.range_snapshot()
        if request.montage_revision != revision:
            raise LiveRecordingAccessError("FAA_PERIOD_MONTAGE_CHANGED", "时段导联修订号与当前会话不一致。")
        if (snapshot.high_watermark_sample is None or snapshot.retained_start_sample is None or
                not snapshot.retained_start_sample <= request.start_sample <= snapshot.high_watermark_sample + 1):
            raise LiveRecordingAccessError("FAA_PERIOD_RANGE_INVALID", "开始边界超出当前会话样本范围。")
        config, _ = LiveFaaAlgorithm().configure(session, {"notch_hz": request.notch_hz})
        if config._montage_revision != revision:
            raise LiveRecordingAccessError("FAA_PERIOD_MONTAGE_CHANGED", "开始准备期间导联已变化。")
        session_id = session.identity.acquisition_session_id
        key = session_id, request.period_id
        with self._lock:
            if self._closed:
                raise LiveRecordingAccessError("FAA_PERIOD_CLOSED", "时段分析服务已关闭。")
            is_recording, recording_start = self._recording_ranges.get(session_id, (False, 0))
            if request.source_scope == "recording" and (not is_recording or request.start_sample < recording_start):
                raise LiveRecordingAccessError("FAA_PERIOD_RECORDING_REQUIRED", "录制时段只能从连续录制样本内开始。")
            if key in self._periods or any(k[0] == session_id and p.result.state == "collecting" for k, p in self._periods.items()):
                raise LiveRecordingAccessError("FAA_PERIOD_CONFLICT", "同一会话仅允许一个活动时段，时段 ID 不得重复。")
            if sum(p.result.state in ("collecting", "running") for p in self._periods.values()) >= 8:
                raise LiveRecordingAccessError("FAA_PERIOD_BUSY", "时段分析任务已满，请等待已结束时段完成。")
            self._generation += 1
            result = FaaPeriodResult(generation=self._generation, acquisition_session_id=session_id, period_id=request.period_id,
                label=request.label, state="collecting", source_scope=request.source_scope, montage_revision=revision,
                start_sample=request.start_sample, end_sample=request.start_sample, sampling_rate_hz=session.sampling_rate_hz,
                discard_s=request.discard_s, channels=config.channels)
            period = self._periods[key] = _Period(request.model_copy(deep=True), config, result)
            self._trim(session_id)
            self._capture(period, session, request.start_sample, snapshot.high_watermark_sample + 1)
            return period.result.model_copy(deep=True)

    def capture(self, session: LiveRecordingAccessSession, start: int, end: int, *, recording: bool):
        """Called after accepted transport batches; never performs scientific filtering."""
        with self._lock:
            session_id = session.identity.acquisition_session_id
            if self._recording_ranges.get(session_id, (None, 0))[0] != recording:
                self._recording_ranges[session_id] = recording, start
            for (session_id, _), period in self._periods.items():
                if session_id != session.identity.acquisition_session_id or period.result.state != "collecting":
                    continue
                if period.request.source_scope == "recording" and not recording:
                    self._interrupt(period, "FAA_PERIOD_RECORDING_PAUSED", "录制已暂停或结束，此时段已中断。")
                else:
                    self._capture(period, session, start, end)

    def _capture(self, period: _Period, session: LiveRecordingAccessSession, start: int, end: int):
        result = period.result
        if session.montage_revision != result.montage_revision:
            self._interrupt(period, "FAA_PERIOD_MONTAGE_CHANGED", "导联变化，此时段已中断。")
            return
        if end <= result.end_sample:
            return
        if start > result.end_sample:
            self._interrupt(period, "FAA_PERIOD_SOURCE_GAP", "时段输入存在样本缺口。")
            return
        limit = result.start_sample + int(round(1800 * session.sampling_rate_hz))
        stop = min(end, limit)
        try:
            block = session.read_samples(result.end_sample, stop, result.channels)
        except LiveRecordingAccessError as exc:
            self._interrupt(period, exc.code, str(exc))
            return
        if block.source_identity.montage_revision != result.montage_revision:
            self._interrupt(period, "FAA_PERIOD_MONTAGE_CHANGED", "读取期间导联变化，此时段已中断。")
            return
        if block.unavailable_intervals or not np.isfinite(block.values_v).all():
            self._interrupt(period, "FAA_PERIOD_SOURCE_GAP", "时段包含缺失样本或无效来源。")
            return
        period.chunks.append(block.values_v.copy())
        period.result = result.model_copy(update={"end_sample": stop, "truncated": end >= limit})
        if stop == limit:
            self._submit(period)

    def finish(self, session_id: str, period_id: str, request: FaaPeriodFinish) -> FaaPeriodResult:
        with self._lock:
            period = self._require(session_id, period_id)
            result = period.result
            if request.montage_revision != result.montage_revision:
                raise LiveRecordingAccessError("FAA_PERIOD_MONTAGE_CHANGED", "结束边界的导联修订号不一致。")
            if period.finished_at is not None:
                if request.end_sample != period.finished_at and not (result.truncated and request.end_sample >= period.finished_at):
                    raise LiveRecordingAccessError("FAA_PERIOD_FINISH_CONFLICT", "该时段已在其他边界结束。")
                return result.model_copy(deep=True)
            if result.state != "collecting":
                return result.model_copy(deep=True)
            if not result.start_sample < request.end_sample <= result.end_sample:
                raise LiveRecordingAccessError("FAA_PERIOD_RANGE_INVALID", "结束边界不在已接收的有效时段内，请稍后重试。")
            count = request.end_sample - result.start_sample
            values = np.concatenate(period.chunks)[:count].copy()
            period.chunks = [values]
            period.result = result.model_copy(update={"end_sample": request.end_sample})
            self._submit(period)
            return period.result.model_copy(deep=True)

    def _submit(self, period: _Period):
        period.finished_at = period.result.end_sample
        period.result = period.result.model_copy(update={"state": "running"})
        values = np.concatenate(period.chunks)
        period.chunks.clear()
        period.future = self._workers.submit(self._compute, period, values)

    def _compute(self, period: _Period, values: np.ndarray):
        result, config = period.result, period.config
        try:
            identity = LiveSourceIdentity(result.acquisition_session_id, result.period_id, "faa-period-v1", result.montage_revision)
            block = SampleBlock(identity, result.start_sample, result.end_sample, result.sampling_rate_hz,
                                tuple(result.channels), ("V", "V"), values, ())
            source = prepare_live_electrode_signals(LiveScientificPreprocessingService(max_entries=1),
                result.acquisition_session_id, block, roles=("F3", "F4"), formulas=config._formulas,
                notch_hz=config.notch_hz)
            discard = int(round(result.discard_s * result.sampling_rate_hz))
            report = compute_faa(source.role_signal("F3")[discard:], source.role_signal("F4")[discard:], source.sfreq_hz)
            source.evidence["shared_preprocessing"]["scope"] = "period_local_zero_phase_before_discard"
            completed = result.model_copy(update={
                "state": "ready" if report["faa"] is not None else "unavailable", "value": report["faa"],
                "clean_epochs": report["clean_epochs"], "total_epochs": report["total_epochs"],
                "clean_ratio": report["clean_ratio"],
                "left_alpha_uv2": report["p_f3"] * 1e12 if report["p_f3"] is not None else None,
                "right_alpha_uv2": report["p_f4"] * 1e12 if report["p_f4"] is not None else None,
                "failure_code": None if report["faa"] is not None else "FAA_QUALITY_GATE_FAILED",
                "message": report["reason"] or None,
                "provenance": {"scientific_pipeline": source.evidence, "discard_samples": discard,
                    "duration_s": len(values) / result.sampling_rate_hz,
                    "analyzed_s": max(0, len(values) - discard) / result.sampling_rate_hz,
                    "scope": "period_report", "offline_equivalent": False,
                    "alpha_power_unit": "uV^2", "formula": "ln(P_F4)-ln(P_F3)"},
            })
        except Exception as exc:
            logger.exception("faa_period_failed session=%s period=%s", result.acquisition_session_id, result.period_id)
            completed = result.model_copy(update={"state": "unavailable", "value": None,
                "failure_code": "FAA_PERIOD_COMPUTE_FAILED", "message": str(exc)})
        with self._lock:
            key = result.acquisition_session_id, result.period_id
            if not self._closed and self._periods.get(key) is period:
                period.result = completed

    def get(self, session_id: str, period_id: str) -> FaaPeriodResult:
        with self._lock:
            return self._require(session_id, period_id).result.model_copy(deep=True)

    def cancel(self, session_id: str, period_id: str):
        """Drop buffers and fence any in-flight completion when the owning card closes."""
        with self._lock:
            period = self._periods.pop((session_id, period_id), None)
            if period is not None:
                period.chunks.clear()
                if period.future:
                    period.future.cancel()

    def _require(self, session_id, period_id):
        try:
            return self._periods[session_id, period_id]
        except KeyError as exc:
            raise LiveRecordingAccessError("FAA_PERIOD_NOT_FOUND", "该会话中不存在此 FAA 时段。") from exc

    @staticmethod
    def _interrupt(period, code, message):
        period.chunks.clear()
        period.result = period.result.model_copy(update={"state": "interrupted", "value": None,
                                                         "failure_code": code, "message": message})

    def interrupt_session(self, session_id: str, code: str, message: str):
        with self._lock:
            for (sid, _), period in self._periods.items():
                if sid == session_id and period.result.state == "collecting":
                    self._interrupt(period, code, message)

    def close_session(self, session_id: str):
        with self._lock:
            self._recording_ranges.pop(session_id, None)
            for key in [key for key in self._periods if key[0] == session_id]:
                period = self._periods.pop(key)
                period.chunks.clear()
                if period.future:
                    period.future.cancel()

    def _trim(self, session_id):
        keys = [key for key in self._periods if key[0] == session_id and self._periods[key].result.state not in ("collecting", "running")]
        for key in keys[:-8]:
            self._periods.pop(key)

    def shutdown(self, *, wait: bool = False):
        with self._lock:
            self._closed = True
            for session_id in {key[0] for key in self._periods}:
                self.close_session(session_id)
            self._recording_ranges.clear()
        self._workers.shutdown(wait=wait, cancel_futures=True)
