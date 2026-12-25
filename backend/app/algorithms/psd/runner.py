from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import numpy as np

from app.core.recording_time import covers_duration, floor_sample, sample_coordinate
from app.algorithm_runtime.contracts import (
    AlgorithmConfigBase,
    AlgorithmExecutionSnapshot,
    AlgorithmFailure,
    AlgorithmInputs,
    AlgorithmStructuredResult,
    AlgorithmStructuredSeriesResult,
    StructuredSeriesWindow,
)
from app.algorithm_runtime.on_demand import (
    DynamicSessionIdentity,
    DynamicWindowIdentity,
    DynamicWindowPlan,
    DynamicWindowResult,
)
from app.algorithm_runtime.parameter_schema import AlgorithmParameter, ParameterOption, ParameterSchema
from app.algorithms.spectral_snapshot import spectral_execution_snapshot
from app.scientific.primitives.spectral import band_power
from app.algorithm_runtime.windows import (
    build_dynamic_analysis_frames,
    execute_ordered_frames,
    latest_dynamic_analysis_frame_at_or_before,
)
from app.scientific.contracts.types import SampleRange
from app.scientific.quality import SpectralQualityGateError
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT, FREQUENCY_BANDS_HZ

from .config import PsdConfig
from .manifest import MANIFEST


class PsdAlgorithm:
    manifest = MANIFEST
    windows_independent = True
    on_demand_default_enabled = True
    config_model = PsdConfig
    output_schema = MANIFEST.output_schema
    BAND_SHARE_LABELS = tuple(name for name, _, _ in FREQUENCY_BANDS_HZ)
    BAND_SHARE_RANGES = tuple((low, high) for _, low, high in FREQUENCY_BANDS_HZ)
    window_policy_version = "psd-dynamic-window-v1"

    def can_execute_window(self, config: AlgorithmConfigBase) -> bool:
        """PSD is opt-in capable only for its validated dynamic configuration."""
        return isinstance(config, PsdConfig) and config.mode == "dynamic"

    def can_reuse_offline_window(self, result: DynamicWindowResult, *, sampling_rate_hz: float,
                                 config: dict[str, Any] | None = None) -> bool:
        """Opt in to reuse only results on the current dynamic Welch grid."""
        return result.quality == "clean" and result.failure is None and np.array_equal(
            np.asarray(result.axes["frequency_hz"], dtype=float),
            self._frequency_axis(sampling_rate_hz, 1.0, 50.0),
        )

    def plan_window(self, inputs: AlgorithmInputs, config: PsdConfig, cursor_sample: int,
                    session_identity: DynamicSessionIdentity) -> DynamicWindowPlan:
        """Resolve the latest endpoint-aligned PSD frame already reached."""
        if not self.can_execute_window(config):
            raise ValueError("PSD on-demand capability requires dynamic mode")
        if cursor_sample < 0:
            raise ValueError("cursor sample must be non-negative")
        window_s = config.window_s or self.manifest.dynamic_policy.default_window_s
        step_s = config.step_s or self.manifest.dynamic_policy.refresh_step_s
        cursor_s = cursor_sample / inputs.sfreq_hz
        frame = latest_dynamic_analysis_frame_at_or_before(
            config.start_s, config.end_s, duration_s=inputs.duration_s,
            window_s=window_s, step_s=step_s, cursor_s=cursor_s,
            minimum_window_s=self.manifest.dynamic_policy.minimum_window_s,
            allow_warmup=self.manifest.dynamic_policy.allow_warmup,
        )
        if frame is None:
            start_s = min(max(cursor_s, 0.0), inputs.duration_s)
            end_s = min(inputs.duration_s, start_s + 1.0 / inputs.sfreq_hz)
            if end_s <= start_s:
                start_s = max(0.0, inputs.duration_s - 1.0 / inputs.sfreq_hz)
                end_s = inputs.duration_s
            return DynamicWindowPlan(
                session_identity=session_identity, cursor_sample=cursor_sample, cursor_s=cursor_s,
                start_sample=floor_sample(start_s, inputs.sfreq_hz),
                end_sample=max(int(np.ceil(sample_coordinate(end_s, inputs.sfreq_hz))), floor_sample(start_s, inputs.sfreq_hz) + 1),
                start_s=start_s, end_s=end_s,
                state="insufficient_data", reason="cursor has no policy-eligible PSD frame",
            )
        sample_range = SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, inputs.sfreq_hz)
        return DynamicWindowPlan(
            session_identity=session_identity, cursor_sample=cursor_sample, cursor_s=cursor_s,
            start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
            start_s=frame.window_start_s, end_s=frame.window_end_s,
        )

    def execute_window(self, inputs: AlgorithmInputs, config: PsdConfig,
                       plan: DynamicWindowPlan, identity: DynamicWindowIdentity,
                       check_cancelled: Callable[[], None] | None = None) -> DynamicWindowResult:
        """Execute exactly one PSD frame through the existing full-record source cache."""
        fixed_frequencies = self._frequency_axis(inputs.sfreq_hz, 1.0, 50.0)
        if plan.state != "planned":
            return DynamicWindowResult(
                identity=identity, state="insufficient_data", output_kind="frequency_series",
                axes={"frequency_hz": fixed_frequencies}, axis_units={"frequency_hz": "Hz"},
                arrays={"psd": np.full((len(inputs.channels), fixed_frequencies.size), np.nan), "band_share": np.full((len(inputs.channels), 5), np.nan)},
                array_units={"psd": "V^2/Hz", "band_share": "ratio"}, quality="insufficient_data",
                failure={"code": "PSD_WINDOW_INSUFFICIENT_DATA", "message": plan.reason or "window unavailable"},
            )
        if check_cancelled is not None:
            check_cancelled()
        try:
            spectrum = self._load(
                inputs.payload, channels=list(inputs.channels), start_s=plan.start_s,
                window_s=plan.end_s - plan.start_s,
                filter_low_hz=ANALYSIS_CONTRACT["bandpass_hz"][0], filter_high_hz=ANALYSIS_CONTRACT["bandpass_hz"][1],
                output_low_hz=1.0, output_high_hz=50.0, notch_hz=config.notch_hz,
            )
            if check_cancelled is not None:
                check_cancelled()
            frequencies = np.asarray(spectrum.freqs, dtype=float)
            evidence = self._dynamic_evidence(spectrum)
            if spectrum.gate_failed:
                raise SpectralQualityGateError(evidence["source_quality"])
            values, band_share, channel_quality = self._channel_rows(spectrum, inputs.channels, frequencies)
            if all(item.get("status") == "unavailable" for item in channel_quality):
                return DynamicWindowResult(
                    identity=identity, state="unavailable", output_kind="frequency_series",
                    axes={"frequency_hz": frequencies}, axis_units={"frequency_hz": "Hz"},
                    arrays={"psd": values, "band_share": band_share},
                    array_units={"psd": "V^2/Hz", "band_share": "ratio"}, quality="unavailable",
                    evidence={**evidence, "extensions": {"channel_quality": {
                        "by_channel": dict(zip(inputs.channels, channel_quality, strict=True)),
                    }}},
                    failure={"code": "PSD_WINDOW_CHANNELS_UNAVAILABLE",
                             "message": "当前动态窗口的所有请求通道均不可用"},
                )
            window_quality = "clean" if all(item.get("status") == "clean" for item in channel_quality) else "partial"
            return DynamicWindowResult(
                identity=identity, state="ready", output_kind="frequency_series",
                axes={"frequency_hz": frequencies}, axis_units={"frequency_hz": "Hz"},
                arrays={"psd": values, "band_share": band_share},
                array_units={"psd": "V^2/Hz", "band_share": "ratio"}, quality=window_quality,
                evidence={**evidence, "extensions": {"channel_quality": {"by_channel": dict(zip(inputs.channels, channel_quality, strict=True))}}},
                provenance={"preprocessing_scope": "whole_recording_before_window_slice"},
            )
        except SpectralQualityGateError as exc:
            return DynamicWindowResult(
                identity=identity, state="rejected", output_kind="frequency_series",
                axes={"frequency_hz": fixed_frequencies}, axis_units={"frequency_hz": "Hz"},
                arrays={"psd": np.full((len(inputs.channels), fixed_frequencies.size), np.nan), "band_share": np.full((len(inputs.channels), 5), np.nan)},
                array_units={"psd": "V^2/Hz", "band_share": "ratio"}, quality="gate_failed",
                evidence={"source_quality": dict(exc.quality), "spectral_evidence": dict(exc.quality.get("evidence", {})),
                          "calculation_trace": {"algorithm": "welch_psd", "window_policy_version": self.window_policy_version}},
                provenance={"preprocessing_scope": "whole_recording_before_window_slice"},
                failure={"code": "PSD_WINDOW_QUALITY_GATE_FAILED", "message": "当前动态窗口未通过 PSD 质量门", "details": dict(exc.quality)},
            )
        except ValueError as exc:
            return DynamicWindowResult(
                identity=identity, state="unavailable", output_kind="frequency_series",
                axes={"frequency_hz": fixed_frequencies}, axis_units={"frequency_hz": "Hz"},
                arrays={"psd": np.full((len(inputs.channels), fixed_frequencies.size), np.nan), "band_share": np.full((len(inputs.channels), 5), np.nan)},
                array_units={"psd": "V^2/Hz", "band_share": "ratio"}, quality="unavailable",
                failure={"code": "PSD_WINDOW_UNAVAILABLE", "message": str(exc)},
            )

    @classmethod
    def _band_shares(cls, frequencies: np.ndarray, values: np.ndarray) -> np.ndarray:
        frequencies = np.asarray(frequencies, dtype=float)
        values = np.asarray(values, dtype=float)
        is_1d = values.ndim == 1
        matrix = values[None, :] if is_1d else values
        powers = np.full((matrix.shape[0], 5), np.nan, dtype=float)
        if (
            frequencies.size >= 2
            and frequencies[0] <= cls.BAND_SHARE_RANGES[0][0]
            and frequencies[-1] >= cls.BAND_SHARE_RANGES[-1][1]
        ):
            for index, (low_hz, high_hz) in enumerate(cls.BAND_SHARE_RANGES):
                try:
                    powers[:, index] = np.asarray(band_power(frequencies, matrix, low_hz, high_hz), dtype=float)
                except ValueError:
                    powers.fill(np.nan)
                    break
            totals = np.nansum(powers, axis=1)
            valid = np.all(np.isfinite(powers), axis=1) & (totals > 0)
            powers[valid] = powers[valid] / totals[valid, None]
            powers[~valid] = np.nan
        return powers[0] if is_1d else powers

    @classmethod
    def _band_share_trace(cls) -> dict[str, Any]:
        return {"band_share_labels": list(cls.BAND_SHARE_LABELS), "band_share_ranges_hz": [list(item) for item in cls.BAND_SHARE_RANGES]}

    @classmethod
    def _channel_rows(cls, spectrum: Any, channels: tuple[str, ...], frequencies: np.ndarray) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
        values = np.asarray(spectrum.psd, dtype=float)
        if values.ndim != 2 or values.shape != (len(channels), frequencies.size):
            raise ValueError("PSD channel matrix does not match the ordered frequency axis")
        raw_quality = getattr(spectrum, "evidence", {}).get("channel_quality", {})
        if not isinstance(raw_quality, Mapping) or set(raw_quality) != set(channels):
            raise ValueError("PSD channel quality must align with channel_order")
        rows = values.copy()
        shares = np.full((len(channels), 5), np.nan, dtype=float)
        valid_mask = np.zeros(len(channels), dtype=bool)
        normalized: list[dict[str, Any]] = []
        for index, channel in enumerate(channels):
            item = raw_quality[channel]
            quality = dict(item)
            if quality.get("status") not in {"clean", "warning", "unavailable"}:
                raise ValueError("PSD channel quality has an undeclared status")
            if quality.get("status") == "unavailable" or not np.isfinite(rows[index]).all():
                rows[index] = np.nan
                quality["status"] = "unavailable"
                quality.setdefault("reasons", ["non_finite"])
            else:
                valid_mask[index] = True
            normalized.append(quality)
        if np.any(valid_mask):
            shares[valid_mask] = cls._band_shares(frequencies, rows[valid_mask])
        return rows, shares, normalized

    def parameter_schema(self) -> ParameterSchema:
        return ParameterSchema(parameters=[
            AlgorithmParameter(key="channels", label_zh="分析通道", value_type="string_list", description_zh="按顺序提供一个或多个原始记录通道。"),
            AlgorithmParameter(key="mode", label_zh="分析模式", value_type="enum", options=[ParameterOption(value="static", label_zh="静态"), ParameterOption(value="dynamic", label_zh="动态")]),
            AlgorithmParameter(key="start_s", label_zh="分析开始", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="end_s", label_zh="分析结束", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="low_hz", label_zh="高通截止频率", value_type="number", unit="Hz", minimum=0, default=1.0, step=0.1),
            AlgorithmParameter(key="high_hz", label_zh="低通截止频率", value_type="number", unit="Hz", minimum=0, default=50.0, step=0.1),
            AlgorithmParameter(key="notch_hz", label_zh="陷波频率", value_type="enum", required=False, default=50.0, options=[ParameterOption(value=0.0, label_zh="关闭"), ParameterOption(value=50.0, label_zh="50 Hz"), ParameterOption(value=60.0, label_zh="60 Hz")]),
            AlgorithmParameter(key="window_s", label_zh="动态窗口", value_type="number", unit="s", minimum=4, step=1),
            AlgorithmParameter(key="step_s", label_zh="动态步长", value_type="number", unit="s", minimum=1, step=1),
        ])

    def requested_channels(self, config: AlgorithmConfigBase) -> list[str]:
        return list(config.channels)

    def execution_snapshot(self, config: AlgorithmConfigBase) -> AlgorithmExecutionSnapshot:
        snapshot = spectral_execution_snapshot(config, low_hz=ANALYSIS_CONTRACT["bandpass_hz"][0],
                                               high_hz=ANALYSIS_CONTRACT["bandpass_hz"][1], notch_hz=config.notch_hz)
        snapshot.window["output_frequency_range_hz"] = (
            [1.0, 50.0] if config.mode == "dynamic" else [config.low_hz, config.high_hz]
        )
        return snapshot

    def resolve_inputs(self, recording: Any, config: PsdConfig) -> AlgorithmInputs:
        labels = list(getattr(recording, "channel_names", getattr(recording, "channels", [])))
        lookup = {str(label).casefold(): str(label) for label in labels}
        selected = [lookup.get(item.casefold()) for item in config.channels]
        if any(item is None for item in selected):
            missing = [name for name, value in zip(config.channels, selected, strict=True) if value is None]
            raise ValueError(f"未知原始通道: {', '.join(missing)}")
        ordered = [str(item) for item in selected]
        if config.end_s > float(recording.duration_s):
            raise ValueError("PSD 分析范围超出记录时长")
        if not covers_duration(config.start_s, config.end_s, 4.0):
            raise ValueError("PSD 分析区间至少需要 4 秒")
        if config.high_hz >= float(recording.sfreq_hz) / 2.0:
            raise ValueError(f"PSD 最高频率必须低于奈奎斯特频率（{float(recording.sfreq_hz) / 2:g}Hz）")
        if float(recording.sfreq_hz) / 2.0 <= 50.0:
            raise ValueError("PSD 共享分析预处理固定为 1–50 Hz，记录奈奎斯特频率必须高于 50 Hz")
        return AlgorithmInputs(
            recording_id=str(getattr(recording, "id", "unknown")), channel=ordered[0], channels=tuple(ordered),
            sfreq_hz=float(recording.sfreq_hz), duration_s=float(recording.duration_s), payload=recording,
        )

    @staticmethod
    def _load(recording: Any, *, channels: list[str], start_s: float, window_s: float, filter_low_hz: float, filter_high_hz: float, output_low_hz: float, output_high_hz: float, notch_hz: float | None) -> Any:
        return recording.load_spectrum(
            start_s=start_s, window_s=window_s, channels=channels,
            filter_low_hz=filter_low_hz, filter_high_hz=filter_high_hz,
            output_low_hz=output_low_hz, output_high_hz=output_high_hz,
            notch_hz=notch_hz, quality_policy="per_channel_annotation",
        )

    def execute_static(self, inputs: AlgorithmInputs, config: PsdConfig) -> AlgorithmStructuredResult:
        spectrum = self._load(
            inputs.payload, channels=list(inputs.channels), start_s=config.start_s,
            window_s=config.end_s - config.start_s,
            filter_low_hz=ANALYSIS_CONTRACT["bandpass_hz"][0], filter_high_hz=ANALYSIS_CONTRACT["bandpass_hz"][1],
            output_low_hz=config.low_hz, output_high_hz=config.high_hz,
            notch_hz=config.notch_hz,
        )
        requested = {"start_s": config.start_s, "end_s": config.end_s}
        source_quality = {
            "clean_segments": spectrum.clean_epochs,
            "total_segments": spectrum.total_epochs,
            "clean_ratio": spectrum.signal_quality,
            "gate_failed": spectrum.gate_failed,
            "rejected_reasons": list(spectrum.rejected_reasons),
        }
        spectral_evidence = dict(getattr(spectrum, "evidence", {}))
        if isinstance(spectral_evidence.get("amplitude"), dict):
            source_quality["amplitude"] = spectral_evidence["amplitude"]
        evidence = {
            "source_quality": source_quality,
            "spectral_evidence": spectral_evidence,
            "calculation_trace": {"algorithm": "welch_psd"},
        }
        frequencies = np.asarray(spectrum.freqs, dtype=float)
        if spectrum.gate_failed:
            failure = AlgorithmFailure(
                code="PSD_QUALITY_GATE_FAILED",
                message="当前分析区间未通过 PSD 质量门",
                detail=source_quality,
            )
            return AlgorithmStructuredResult(
                output_kind="frequency_series", channel_order=list(inputs.channels),
                axes={"frequency_hz": frequencies}, axis_units={"frequency_hz": "Hz"},
                arrays={"psd": np.full((len(inputs.channels), frequencies.size), np.nan), "band_share": np.full((len(inputs.channels), 5), np.nan)}, array_units={"psd": "V^2/Hz", "band_share": "ratio"},
                requested_range=requested, actual_range=requested, quality="gate_failed",
                failure=failure, evidence=evidence,
            )
        values, band_share, channel_quality = self._channel_rows(spectrum, inputs.channels, frequencies)
        overall_quality = "clean" if all(item.get("status") == "clean" for item in channel_quality) else "partial"
        evidence["calculation_trace"] = {"algorithm": "welch_psd", **self._band_share_trace()}
        return AlgorithmStructuredResult(
            output_kind="frequency_series", channel_order=list(inputs.channels),
            axes={"frequency_hz": frequencies}, axis_units={"frequency_hz": "Hz"},
            arrays={"psd": values, "band_share": band_share}, array_units={"psd": "V^2/Hz", "band_share": "ratio"},
            requested_range=requested, actual_range=requested, quality=overall_quality,
            evidence={**evidence, "extensions": {"channel_quality": {"by_channel": dict(zip(inputs.channels, channel_quality, strict=True))}}},
        )

    def execute_dynamic(self, inputs: AlgorithmInputs, config: PsdConfig) -> AlgorithmStructuredSeriesResult:
        window_s = config.window_s or self.manifest.dynamic_policy.default_window_s
        step_s = config.step_s or self.manifest.dynamic_policy.refresh_step_s
        frames = build_dynamic_analysis_frames(
            config.start_s, config.end_s, duration_s=inputs.duration_s,
            window_s=window_s, step_s=step_s,
            minimum_window_s=self.manifest.dynamic_policy.minimum_window_s,
            allow_warmup=self.manifest.dynamic_policy.allow_warmup,
        )
        if not frames:
            raise ValueError("PSD 动态分析区间没有可执行窗口")

        rows: list[np.ndarray] = []
        band_share_rows: list[np.ndarray] = []
        windows: list[StructuredSeriesWindow] = []
        # Welch's segment size is fixed at four seconds. Dynamic warm-up
        # windows may be rejected, but they must not decide a different matrix
        # shape from later complete windows.
        # Dynamic PSD is a time trend over a stable display axis. Its axis is
        # intentionally independent from the static PSD range controls.
        fixed_trend_axis = True
        trend_low_hz, trend_high_hz = 1.0, 50.0
        if trend_high_hz >= inputs.sfreq_hz / 2.0:
            raise ValueError("动态 PSD 的固定趋势范围 1–50 Hz 超出奈奎斯特频率")
        frequencies = self._frequency_axis(inputs.sfreq_hz, trend_low_hz, trend_high_hz)
        if (
            callable(getattr(inputs.payload, "iter_batch_annotated_spectra", None))
            and type(self)._load is PsdAlgorithm._load
            and "load_spectrum" not in getattr(getattr(inputs.payload, "_spectral_analysis", None), "__dict__", {})
        ):
            from .batch_runner import execute_psd_dynamic_batch

            return execute_psd_dynamic_batch(
                self, inputs, config, frames, window_s=window_s, step_s=step_s,
                frequencies=frequencies, trend_low_hz=trend_low_hz, trend_high_hz=trend_high_hz,
            )
        def execute_frame(frame: Any) -> tuple[np.ndarray, np.ndarray, StructuredSeriesWindow]:
            sample_range = SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, inputs.sfreq_hz)
            failure = None
            quality = "clean"
            state = frame.state
            evidence: dict[str, Any] = {}
            try:
                cached = None
                if inputs.execution_context is not None and hasattr(inputs.execution_context, "cached_window"):
                    cached = inputs.execution_context.cached_window(sample_range.start_sample, sample_range.end_sample)
                if cached is not None:
                    if cached.state == "ready":
                        row = np.asarray(cached.arrays["psd"], dtype=float)
                        evidence = dict(cached.evidence)
                        window = StructuredSeriesWindow(
                            start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
                            start_s=frame.window_start_s, end_s=frame.window_end_s,
                            state=frame.state, quality=cached.quality, evidence=evidence,
                        )
                        return row, np.asarray(cached.arrays["band_share"], dtype=float), window
                    if cached.state == "rejected":
                        raise SpectralQualityGateError((cached.failure or {}).get("details", {}))
                    raise ValueError((cached.failure or {}).get("message", "cached PSD window unavailable"))
                spectrum = self._load(
                    inputs.payload, channels=list(inputs.channels),
                    start_s=frame.window_start_s, window_s=frame.actual_window_s,
                    filter_low_hz=ANALYSIS_CONTRACT["bandpass_hz"][0], filter_high_hz=ANALYSIS_CONTRACT["bandpass_hz"][1],
                    output_low_hz=trend_low_hz, output_high_hz=trend_high_hz,
                    notch_hz=config.notch_hz,
                )
                current_frequencies = np.asarray(spectrum.freqs, dtype=float)
                if not np.array_equal(frequencies, current_frequencies):
                    raise ValueError("PSD 动态窗口返回的频率轴与本次 Welch 合同不一致")
                row, band_share, channel_quality = self._channel_rows(
                    spectrum, inputs.channels, current_frequencies,
                )
                evidence = self._dynamic_evidence(spectrum)
                evidence["extensions"] = {"channel_quality": {"by_channel": dict(zip(inputs.channels, channel_quality, strict=True))}}
                if all(item.get("status") == "unavailable" for item in channel_quality):
                    quality = "unavailable"
                    state = "Unavailable"
                    failure = AlgorithmFailure(
                        code="PSD_WINDOW_CHANNELS_UNAVAILABLE",
                        message="当前动态窗口的所有请求通道均不可用",
                    )
                else:
                    quality = "clean" if all(item.get("status") == "clean" for item in channel_quality) else "partial"
            except SpectralQualityGateError as exc:
                row = np.full((len(inputs.channels), frequencies.size), np.nan, dtype=float)
                band_share = np.full((len(inputs.channels), 5), np.nan, dtype=float)
                quality = "gate_failed"
                state = "Rejected"
                evidence = {"source_quality": dict(exc.quality), "spectral_evidence": dict(exc.quality.get("evidence", {}))}
                failure = AlgorithmFailure(
                    code="PSD_WINDOW_QUALITY_GATE_FAILED",
                    message="当前动态窗口未通过 PSD 质量门",
                    detail=dict(exc.quality),
                )
            except ValueError as exc:
                row = np.full((len(inputs.channels), frequencies.size), np.nan, dtype=float)
                band_share = np.full((len(inputs.channels), 5), np.nan, dtype=float)
                quality = "unavailable"
                state = "Unavailable"
                failure = AlgorithmFailure(code="PSD_WINDOW_UNAVAILABLE", message=str(exc))
            window = StructuredSeriesWindow(
                start_sample=sample_range.start_sample, end_sample=sample_range.end_sample,
                start_s=frame.window_start_s, end_s=frame.window_end_s,
                state=state, quality=quality, failure=failure, evidence=evidence,
            )
            return row, band_share, window

        results = execute_ordered_frames(
            frames, execute_frame, inputs.execution_context,
            independent=self.windows_independent,
        )
        rows = [result[0] for result in results]
        band_share_rows = [result[1] for result in results]
        windows = [result[2] for result in results]

        state_values = {window.state for window in windows}
        overall = "clean" if state_values == {"Complete"} else "partial"
        return AlgorithmStructuredSeriesResult(
            output_kind="frequency_series", channel_order=list(inputs.channels),
            axes={"frequency_hz": frequencies}, axis_units={"frequency_hz": "Hz"},
            arrays={"psd": np.stack(rows), "band_share": np.stack(band_share_rows)}, array_units={"psd": "V^2/Hz", "band_share": "ratio"},
            windows=windows,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": windows[0].start_s, "end_s": windows[-1].end_s},
            quality=overall,
            evidence={
                "source_quality": {}, "spectral_evidence": {},
                "calculation_trace": {
                    "algorithm": "welch_psd", "window_s": window_s, "step_s": step_s,
                    "filter_frequency_range_hz": {
                        "low_hz": ANALYSIS_CONTRACT["bandpass_hz"][0],
                        "high_hz": ANALYSIS_CONTRACT["bandpass_hz"][1],
                    },
                    "output_frequency_range_hz": {"low_hz": 1.0, "high_hz": 50.0},
                    "trend_frequency_range_hz": [float(trend_low_hz), float(trend_high_hz)] if fixed_trend_axis else None,
                    **self._band_share_trace(),
                },
            },
        )

    @staticmethod
    def _dynamic_evidence(spectrum: Any) -> dict[str, Any]:
        spectral = dict(getattr(spectrum, "evidence", {}))
        quality = {"clean_segments": spectrum.clean_epochs, "total_segments": spectrum.total_epochs,
                   "clean_ratio": spectrum.signal_quality, "gate_failed": spectrum.gate_failed,
                   "rejected_reasons": list(spectrum.rejected_reasons)}
        if isinstance(spectral.get("amplitude"), dict):
            quality["amplitude"] = spectral["amplitude"]
        return {"source_quality": quality, "spectral_evidence": spectral,
                "calculation_trace": {
                    "filter_frequency_range_hz": {
                        "low_hz": ANALYSIS_CONTRACT["bandpass_hz"][0],
                        "high_hz": ANALYSIS_CONTRACT["bandpass_hz"][1],
                    },
                    "output_frequency_range_hz": {"low_hz": 1.0, "high_hz": 50.0}}}

    @staticmethod
    def _frequency_axis(sfreq_hz: float, low_hz: float = 1.0, high_hz: float = 30.0) -> np.ndarray:
        full = np.fft.rfftfreq(int(round(4.0 * sfreq_hz)), 1.0 / sfreq_hz)
        return full[(full >= low_hz) & (full <= high_hz)]
