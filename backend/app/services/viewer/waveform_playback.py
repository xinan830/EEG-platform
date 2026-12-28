"""独立于分析流程的 BDF/EDF 连续波形回放基础组件。"""

from __future__ import annotations

import asyncio
import queue
import threading
import time
from typing import Any
from uuid import uuid4

import numpy as np

from app.models.recording import RecordingSummary
from app.services.viewer.waveform_wire import WAVEFORM_BINARY_ENCODING, encode_waveform_binary
from app.services.viewer.montage import apply_montage, build_montage
from app.services.viewer.waveform_filter import DEFAULT_DISPLAY_FILTERS, DISPLAY_FILTER_CONTRACT, DisplaySignalFilter


DISPLAY_CHANNEL_GROUPS = (
    ("FZ",),
    ("PZ",),
    ("OZ", "O2", "O1"),
    ("F3",),
    ("F4",),
)

DISPLAY_FILTER_CHUNK_SECONDS = DISPLAY_FILTER_CONTRACT["chunk_seconds"]
DISPLAY_READ_AHEAD_SECONDS = DISPLAY_FILTER_CONTRACT["read_ahead_seconds"]

def select_display_channels(
    names: list[str],
    limit: int = 5,
    requested_names: list[str] | None = None,
) -> tuple[list[int], list[str]]:
    """选择显示通道；用户选择时保持其顺序，未选择时使用默认五通道。"""
    available = [str(name) for name in names]
    by_upper = {name.upper(): index for index, name in enumerate(available)}
    if requested_names is not None:
        indices = []
        for requested in requested_names:
            index = by_upper.get(str(requested).upper())
            if index is not None and index not in indices:
                indices.append(index)
        if not indices:
            raise ValueError("所选显示通道不存在于录制文件")
        return indices, [available[index] for index in indices]
    indices: list[int] = []
    for candidates in DISPLAY_CHANNEL_GROUPS:
        index = next((by_upper[name] for name in candidates if name in by_upper), None)
        if index is not None and index not in indices:
            indices.append(index)
        if len(indices) == limit:
            break
    for index in range(len(available)):
        if len(indices) == limit:
            break
        if index not in indices:
            indices.append(index)
    return indices, [available[index] for index in indices]


class WaveformPlaybackSession:
    """只负责波形的连续 BDF/EDF 回放，不依赖分析通道映射。"""

    def __init__(self, recording: RecordingSummary, recordings: Any, requested_channels: list[str] | None = None, montage_id: str = "original", average_exclude: list[str] | None = None, custom_montage: list[dict[str, object]] | None = None):
        self.id = uuid4().hex
        self.recording_id = recording.id
        self._recording = recording
        self._recordings = recordings
        self._outbound: queue.Queue[dict[str, Any] | bytes] = queue.Queue(maxsize=240)
        self._control: queue.Queue[dict[str, Any]] = queue.Queue()
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._speed = 1.0
        self._filter_settings = dict(DEFAULT_DISPLAY_FILTERS)
        self._requested_channels = requested_channels
        self._montage_id = montage_id or "original"
        self._average_exclude = average_exclude or []
        self._custom_montage = custom_montage or []
        self._channels_changed = False
        self._thread: threading.Thread | None = None
        self.status = "created"

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name=f"waveform-{self.id[:8]}")
            self._thread.start()

    def control(self, action: str, **payload: Any) -> dict[str, Any]:
        allowed = {"pause", "resume", "restart", "seek", "set_speed", "set_filters", "set_channels", "stop"}
        if action not in allowed:
            raise ValueError("不支持的波形回放控制指令")
        if action == "set_speed" and float(payload.get("speed", 0)) not in {1.0, 2.0, 4.0}:
            raise ValueError("回放倍速仅支持 1x、2x、4x")
        if action == "seek" and float(payload.get("position_s", -1)) < 0:
            raise ValueError("定位时间不能小于 0")
        if action == "set_filters":
            self._validate_filter_settings({**self._filter_settings, **payload})
        if action == "set_channels":
            channels = payload.get("channels")
            if not isinstance(channels, list) or not channels or not all(isinstance(name, str) and name.strip() for name in channels):
                raise ValueError("至少选择一个有效显示通道")
        self._control.put({"action": action, **payload})
        return {"session_id": self.id, "status": self.status, "action": action}

    @staticmethod
    def _validate_filter_settings(settings: dict[str, Any]) -> None:
        low_cut = float(settings.get("low_cut_hz", DEFAULT_DISPLAY_FILTERS["low_cut_hz"]))
        high_cut = float(settings.get("high_cut_hz", DEFAULT_DISPLAY_FILTERS["high_cut_hz"]))
        notch = settings.get("notch_hz")
        if not 0 < low_cut < high_cut:
            raise ValueError("低切必须小于高切")
        if notch is not None and float(notch) not in (50.0, 60.0):
            raise ValueError("当前阅图器仅支持关闭、50Hz 或 60Hz 陷波")

    def _create_filter(self, sfreq: float, channel_count: int) -> DisplaySignalFilter:
        return DisplaySignalFilter(
            sfreq=sfreq,
            channel_count=channel_count,
            notch_freq=self._filter_settings["notch_hz"],
            bp_low=self._filter_settings["low_cut_hz"],
            bp_high=self._filter_settings["high_cut_hz"],
            baseline_stabilization=self._filter_settings["baseline_stabilization"],
        )

    @staticmethod
    def _prime_filter(display_filter: DisplaySignalFilter, read_chunk: Any, position: int, chunk_samples: int) -> None:
        """定位后重放从文件起点到目标位置的状态，保证与静态窗口逐点一致。"""
        read_ahead = max(chunk_samples, int(round(display_filter.sfreq * DISPLAY_READ_AHEAD_SECONDS)))
        for cursor in range(0, position, read_ahead):
            display_filter.process(read_chunk(cursor, min(position, cursor + read_ahead)))

    @staticmethod
    def _resolve_reset_position(current: int, seek_to: float | None, sample_count: int, sfreq: float) -> int:
        """参数重建默认从文件开头；显式定位仍可覆盖目标位置。"""
        if seek_to is None:
            return 0
        return min(sample_count, max(0, int(seek_to * sfreq)))

    def _emit(self, payload: dict[str, Any] | bytes) -> None:
        try:
            self._outbound.put_nowait(payload)
        except queue.Full:
            try:
                self._outbound.get_nowait()
            except queue.Empty:
                pass
            self._outbound.put_nowait(payload)

    def _drain_controls(self) -> tuple[bool, float | None]:
        reset = False
        seek_to: float | None = None
        while True:
            try:
                command = self._control.get_nowait()
            except queue.Empty:
                return reset, seek_to
            action = command["action"]
            if action == "pause":
                self._paused.set()
                self.status = "paused"
            elif action == "resume":
                self._paused.clear()
                self.status = "running"
            elif action == "restart":
                reset = True
                seek_to = 0.0
                self._paused.clear()
                self.status = "running"
            elif action == "seek":
                reset = True
                seek_to = float(command["position_s"])
                self._paused.clear()
                self.status = "running"
            elif action == "set_speed":
                self._speed = float(command["speed"])
            elif action == "set_filters":
                self._filter_settings = {
                    **self._filter_settings,
                    **{key: command[key] for key in ("low_cut_hz", "high_cut_hz", "notch_hz", "baseline_stabilization") if key in command},
                }
                reset = True
                # 修改任一滤波参数后统一从文件开头重新播放，避免新旧参数混在同一段波形中。
                seek_to = 0.0
                self._paused.clear()
                self.status = "running"
            elif action == "set_channels":
                self._requested_channels = list(command["channels"])
                self._channels_changed = True
                reset = True
                seek_to = 0.0
                self._paused.clear()
                self.status = "running"
            elif action == "stop":
                self._stop.set()
                self.status = "stopped"

    def _run(self) -> None:
        access_session = None
        try:
            access_session = self._recordings.open_access_session(self._recording, scientific_channels=False)
            sfreq = access_session.sampling_rate_hz
            all_names = list(access_session.channel_names)
            events = access_session.events
            requested = self._requested_channels
            if requested is None and self._montage_id == "original":
                _, requested = select_display_channels(list(all_names))
            definition = build_montage(self._montage_id, list(all_names), requested, self._average_exclude, self._custom_montage)
            names = [item.name for item in definition.channels]
            chunk_samples = max(1, int(round(sfreq * DISPLAY_FILTER_CHUNK_SECONDS)))
            read_ahead_samples = max(chunk_samples, int(round(sfreq * DISPLAY_READ_AHEAD_SECONDS)))
            sample_count = access_session.sample_count

            def read_chunk(start: int, stop: int) -> np.ndarray:
                return access_session.read_samples(start, stop, definition.required_channels).values_v

            position = 0
            event_index = 0
            if self._stop.is_set():
                return
            display_filter = self._create_filter(sfreq, len(definition.required_channels))
            if self._stop.is_set():
                return
            self.status = "running"
            self._emit({
                "type": "info", "sfreq": sfreq, "ch_names": names,
                "duration_s": sample_count / sfreq, "start_s": 0.0,
                "filters": self._filter_settings, "filter_contract": DISPLAY_FILTER_CONTRACT, "waveform_encoding": WAVEFORM_BINARY_ENCODING,
            })

            while not self._stop.is_set() and position < sample_count:
                reset, seek_to = self._drain_controls()
                if reset:
                    position = self._resolve_reset_position(position, seek_to, sample_count, sfreq)
                    if self._channels_changed:
                        definition = build_montage(self._montage_id, list(all_names), self._requested_channels, self._average_exclude, self._custom_montage)
                        names = [item.name for item in definition.channels]
                        self._channels_changed = False
                        self._emit({
                            "type": "info", "sfreq": sfreq, "ch_names": names,
                            "duration_s": sample_count / sfreq, "start_s": position / sfreq,
                            "filters": self._filter_settings, "filter_contract": DISPLAY_FILTER_CONTRACT, "waveform_encoding": WAVEFORM_BINARY_ENCODING,
                        })
                    event_index = next((index for index, event in enumerate(events) if float(event["elapsed_s"]) >= position / sfreq), len(events))
                    display_filter = self._create_filter(sfreq, len(definition.required_channels))
                    self._prime_filter(display_filter, read_chunk, position, chunk_samples)
                    self._emit({"type": "reset", "start_s": position / sfreq, "filters": self._filter_settings})
                if self._paused.is_set():
                    if self._stop.wait(timeout=0.02):
                        break
                    continue

                end = min(sample_count, position + read_ahead_samples)
                chunk = read_chunk(position, end)
                filtered = display_filter.process(chunk)
                for offset in range(0, len(chunk), chunk_samples):
                    if self._stop.is_set():
                        break
                    frame = filtered[offset:offset + chunk_samples]
                    frame_uv = apply_montage(frame, list(definition.required_channels), definition) * 1e6
                    position = position + len(frame)
                    elapsed_s = position / sfreq
                    self._emit(encode_waveform_binary(elapsed_s, frame_uv))
                    while event_index < len(events) and float(events[event_index]["elapsed_s"]) <= elapsed_s:
                        self._emit({"type": "event", **events[event_index]})
                        event_index += 1
                    if self._stop.wait(timeout=len(frame) / sfreq / self._speed):
                        break

            if not self._stop.is_set():
                self.status = "completed"
                self._emit({"type": "completed", "elapsed_s": sample_count / sfreq})
        except Exception as exc:
            self.status = "failed"
            self._emit({"type": "error", "detail": str(exc)})
        finally:
            if access_session is not None:
                access_session.close()

    def close(self, timeout: float = 2.0) -> None:
        """Stop playback thread idempotently and wait briefly for handle release."""
        self._stop.set()
        if self.status not in {"completed", "failed"}:
            self.status = "stopped"
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        self._emit({"type": "stopped"})

    async def next_message(self) -> dict[str, Any] | bytes:
        return await asyncio.to_thread(self._outbound.get)


class WaveformPlaybackService:
    def __init__(self, recordings: Any):
        self.recordings = recordings
        self._lock = threading.RLock()
        self.sessions: dict[str, WaveformPlaybackSession] = {}

    def create(self, recording_id: str, requested_channels: list[str] | None = None, montage_id: str = "original", average_exclude: list[str] | None = None, custom_montage: list[dict[str, object]] | None = None) -> WaveformPlaybackSession:
        recording = self.recordings.require_recording(recording_id)
        session = WaveformPlaybackSession(recording, self.recordings, requested_channels, montage_id, average_exclude, custom_montage)
        with self._lock:
            self.sessions[session.id] = session
        session.start()
        return session

    def require(self, session_id: str) -> WaveformPlaybackSession:
        with self._lock:
            try:
                return self.sessions[session_id]
            except KeyError as exc:
                raise KeyError("波形回放会话不存在") from exc

    def close_session(self, session_id: str) -> bool:
        with self._lock:
            session = self.sessions.pop(session_id, None)
        if session is None:
            return False
        session.close()
        return True

    def close_all(self) -> None:
        with self._lock:
            sessions = tuple(self.sessions.values())
            self.sessions.clear()
        for session in sessions:
            session.close()
