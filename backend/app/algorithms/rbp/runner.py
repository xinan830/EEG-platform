from __future__ import annotations

from typing import Any

import numpy as np

from app.algorithm_runtime.contracts import (AlgorithmConfigBase, AlgorithmExecutionSnapshot,
    AlgorithmFailure, AlgorithmInputs, AlgorithmStructuredResult,
    AlgorithmStructuredSeriesResult, StructuredSeriesWindow)
from app.algorithm_runtime.parameter_schema import AlgorithmParameter, ParameterOption, ParameterSchema
from app.algorithms.spectral_snapshot import spectral_execution_snapshot
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.primitives import uses_default_annotated_gateway
from . import official
from .official import RBP_BANDS, RBP_FILTER_LOW_HZ, RBP_FILTER_HIGH_HZ
from app.algorithm_runtime.windows import build_dynamic_analysis_frames, execute_ordered_frames
from app.scientific.contracts.types import SampleRange

from .config import RbpConfig
from .frame import execute_rbp_frame
from .manifest import MANIFEST
from .window import RbpWindowCapability


class RbpAlgorithm(RbpWindowCapability):
    manifest = MANIFEST
    windows_independent = True
    on_demand_default_enabled = True
    config_model = RbpConfig

    def parameter_schema(self) -> ParameterSchema:
        return ParameterSchema(parameters=[
            AlgorithmParameter(key="channel", label_zh="分析通道", value_type="string", description_zh="从原始记录通道中选择一个通道。"),
            AlgorithmParameter(key="mode", label_zh="分析模式", value_type="enum", options=[ParameterOption(value="static", label_zh="静态"), ParameterOption(value="dynamic", label_zh="动态")]),
            AlgorithmParameter(key="start_s", label_zh="分析开始", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="end_s", label_zh="分析结束", value_type="number", unit="s", minimum=0, step=0.001),
            AlgorithmParameter(key="notch_hz", label_zh="分析陷波", value_type="enum", required=False, default=50.0, options=[ParameterOption(value=0.0, label_zh="关闭"), ParameterOption(value=50.0, label_zh="50 Hz"), ParameterOption(value=60.0, label_zh="60 Hz")]),
        ])

    def requested_channels(self, config: AlgorithmConfigBase) -> list[str]:
        return list(getattr(config, "channels", None) or [config.channel])

    def execution_snapshot(self, config: AlgorithmConfigBase) -> AlgorithmExecutionSnapshot:
        snapshot = spectral_execution_snapshot(config, low_hz=RBP_FILTER_LOW_HZ,
                                               high_hz=RBP_FILTER_HIGH_HZ,
                                               notch_hz=config.notch_hz)
        return snapshot.model_copy(update={"quality_rules": {
            "policy": "per_channel_annotation", "artifact_policy": "retain_with_warning",
            "artifact_peak_uv": snapshot.quality_rules["artifact_peak_uv"],
            "hard_rejections": ["missing_samples", "non_finite", "invalid_total_power"],
        }, "filters": snapshot.filters | {
            "bandpass_hz": [RBP_FILTER_LOW_HZ, RBP_FILTER_HIGH_HZ],
            "notch_hz": config.notch_hz,
            "notch_quality_factor": ANALYSIS_CONTRACT["notch_quality_factor"] if config.notch_hz is not None else None,
        }})

    def resolve_inputs(self, recording: Any, config: RbpConfig) -> AlgorithmInputs:
        labels = list(getattr(recording, "channel_names", getattr(recording, "channels", [])))
        channel = next((str(item) for item in labels if str(item).casefold() == config.channel.casefold()), None)
        if channel is None:
            raise ValueError(f"未知原始通道: {config.channel}")
        if float(getattr(recording, "sfreq_hz", 0.0)) / 2.0 <= RBP_FILTER_HIGH_HZ:
            raise ValueError("RBP 需要采样率高于 100 Hz，才能完整分析 1–50 Hz")
        selected = list(config.channels or [channel])
        resolved = []
        for requested in selected:
            match = next((str(item) for item in labels if str(item).casefold() == requested.casefold()), None)
            if match is None:
                raise ValueError(f"未知原始通道: {requested}")
            resolved.append(match)
        return AlgorithmInputs(recording_id=str(getattr(recording, "id", "unknown")),
            channel=resolved[0], channels=tuple(resolved), sfreq_hz=float(getattr(recording, "sfreq_hz", 1.0)),
            duration_s=float(getattr(recording, "duration_s", config.end_s)), payload=recording)

    def execute_static(self, inputs: AlgorithmInputs, config: RbpConfig) -> AlgorithmStructuredResult:
        frame = execute_rbp_frame(inputs, config.start_s, config.end_s, notch_hz=config.notch_hz)
        return AlgorithmStructuredResult(
            output_kind="algorithm_group", channel_order=list(inputs.channels),
            axes={"time_s": np.asarray([config.end_s]),
                  "channel_index": np.arange(len(inputs.channels), dtype=float)},
            axis_units={"time_s": "s", "channel_index": "index"},
            arrays=frame.arrays, array_units=_rbp_array_units(),
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": config.start_s, "end_s": config.end_s},
            quality=frame.quality, failure=frame.failure, evidence=frame.evidence,
        )

    def execute_dynamic(self, inputs: AlgorithmInputs, config: RbpConfig) -> AlgorithmStructuredSeriesResult:
        window_s = config.window_s or self.manifest.dynamic_policy.default_window_s
        step_s = config.step_s or self.manifest.dynamic_policy.refresh_step_s
        frames = build_dynamic_analysis_frames(
            config.start_s, config.end_s, duration_s=inputs.duration_s,
            window_s=window_s, step_s=step_s,
            minimum_window_s=self.manifest.dynamic_policy.minimum_window_s,
            allow_warmup=self.manifest.dynamic_policy.allow_warmup,
        )
        spectral_analysis = getattr(inputs.payload, "_spectral_analysis", None)
        gateway = getattr(spectral_analysis, "spectral_gateway", None)
        if (frames and callable(getattr(inputs.payload, "iter_batch_annotated_spectra", None))
                and official.five_band_shares is official._DEFAULT_FIVE_BAND_SHARES
                and (gateway is None or uses_default_annotated_gateway(gateway))):
            return self._execute_dynamic_batch(inputs, config, frames, window_s, step_s)
        windows: list[StructuredSeriesWindow] = []
        per_window_failures = []
        values = {name: [] for name in _rbp_array_units()}
        results = execute_ordered_frames(
            frames,
            lambda frame: execute_rbp_frame(inputs, frame.window_start_s, frame.window_end_s,
                                            notch_hz=config.notch_hz),
            inputs.execution_context,
            independent=self.windows_independent,
        )
        for frame, result in zip(frames, results, strict=True):
            for name in values:
                values[name].append(result.arrays[name])
            per_window_failures.append(result.evidence["extensions"]["channel_failures"]["by_channel"])
            sample_range = SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, inputs.sfreq_hz)
            windows.append(StructuredSeriesWindow(
                start_sample=sample_range.start_sample,
                end_sample=sample_range.end_sample,
                start_s=frame.window_start_s, end_s=frame.window_end_s,
                state={"rejected": "Rejected", "unavailable": "Unavailable"}.get(result.state, frame.state),
                quality=result.quality, failure=result.failure,
                evidence=result.evidence, provenance=result.provenance,
            ))
        return AlgorithmStructuredSeriesResult(
            output_kind="algorithm_group", channel_order=list(inputs.channels),
            axes={"time_s": np.asarray([frame.time_s for frame in frames], dtype=float),
                  "channel_index": np.arange(len(inputs.channels), dtype=float)},
            axis_units={"time_s": "s", "channel_index": "index"},
            arrays={name: np.asarray(rows, dtype=float) for name, rows in values.items()},
            array_units=_rbp_array_units(), windows=windows,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": frames[0].window_start_s, "end_s": frames[-1].window_end_s} if frames else None,
            quality="clean" if windows and all(window.quality == "clean" for window in windows) else "partial",
            compact_spectral_window_evidence=True,
            evidence={"extensions": {
                "channel_order": {"channels": list(inputs.channels)},
                "window_channel_failures": {"by_window": per_window_failures},
            }, "calculation_trace": {
                "bands": [name for name, *_ in RBP_BANDS], "window_s": window_s, "step_s": step_s,
            }},
        )

    def _execute_dynamic_batch(
        self, inputs: AlgorithmInputs, config: RbpConfig, frames: list[Any], window_s: float, step_s: float,
    ) -> AlgorithmStructuredSeriesResult:
        sfreq = float(inputs.sfreq_hz)
        total_samples = int(round(inputs.duration_s * sfreq))
        frame_bounds = [
            (sample_range.start_sample, min(total_samples, sample_range.end_sample))
            for frame in frames
            for sample_range in (SampleRange.from_seconds(frame.window_start_s, frame.window_end_s, sfreq),)
        ]
        n_windows, n_channels = len(frames), len(inputs.channels)
        arrays = {name: np.full((n_windows, n_channels), np.nan, dtype=float) for name in _rbp_array_units()}
        windows: list[StructuredSeriesWindow | None] = [None] * n_windows
        per_window_failures: list[dict[str, dict[str, Any]] | None] = [None] * n_windows
        band_names = [name for name, *_ in RBP_BANDS]
        provenance = {
            "preprocessing_scope": "whole_recording_before_window_slice",
            "filter_bandpass_hz": [RBP_FILTER_LOW_HZ, RBP_FILTER_HIGH_HZ],
            "notch_hz": config.notch_hz,
            "notch_quality_factor": ANALYSIS_CONTRACT["notch_quality_factor"] if config.notch_hz is not None else None,
            "custom_frequency_projection_source": "saved_rbp_welch_spectrum",
        }

        for chunk in inputs.payload.iter_batch_annotated_spectra(
            frame_bounds, channels=list(inputs.channels),
            filter_low_hz=RBP_FILTER_LOW_HZ, filter_high_hz=RBP_FILTER_HIGH_HZ,
            output_low_hz=RBP_FILTER_LOW_HZ, output_high_hz=RBP_FILTER_HIGH_HZ,
            notch_hz=config.notch_hz,
            chunk_workers=max(1, int(getattr(inputs.execution_context, "window_parallelism", 1))),
        ):
            valid_mask = chunk.spectra.valid_channels
            if np.any(valid_mask):
                batch_powers, batch_shares, formula_valid, batch_errors = official.five_band_shares_batch(
                    chunk.freqs, chunk.psd[valid_mask],
                )
            else:
                batch_powers = batch_shares = np.empty((0, len(band_names)), dtype=float)
                formula_valid = np.empty(0, dtype=bool)
                batch_errors = []
            valid_positions = np.argwhere(valid_mask)
            formula_positions = valid_positions[formula_valid]
            formula_powers = batch_powers[formula_valid]
            formula_shares = batch_shares[formula_valid]
            formula_windows = chunk.start_index + formula_positions[:, 0]
            formula_channels = formula_positions[:, 1]
            for band_index, name in enumerate(band_names):
                arrays[f"{name}_absolute_power"][formula_windows, formula_channels] = formula_powers[:, band_index]
                arrays[name][formula_windows, formula_channels] = formula_shares[:, band_index]
            flat_pos = 0
            for local_w in range(chunk.stop_index - chunk.start_index):
                global_w = chunk.start_index + local_w
                frame = frames[global_w]
                s_sample, e_sample = frame_bounds[global_w]
                source_quality, spectral_evidence, channel_quality = chunk.build_window_evidence(
                    local_w, s_sample, e_sample,
                )
                warnings = {ch: item for ch, item in channel_quality.items() if item["status"] == "warning"}
                failures: dict[str, dict[str, Any]] = {}
                band_powers: dict[str, dict[str, float]] = {}
                for c_idx, ch_name in enumerate(inputs.channels):
                    if not valid_mask[local_w, c_idx]:
                        failures[ch_name] = {
                            "code": "RBP_CHANNEL_UNAVAILABLE",
                            "message": "当前导联存在缺失或非有限样本",
                            "details": channel_quality[ch_name],
                        }
                        continue
                    err = batch_errors[flat_pos]
                    if err is not None:
                        failures[ch_name] = {"code": "RBP_CHANNEL_UNAVAILABLE", "message": err}
                    else:
                        bp_row, bs_row = batch_powers[flat_pos], batch_shares[flat_pos]
                        band_powers[ch_name] = {name: float(bp_row[b]) for b, name in enumerate(band_names)}
                    flat_pos += 1
                all_failed = len(failures) == n_channels
                quality = "unavailable" if all_failed else ("partial" if failures or warnings else "clean")
                failure = (
                    AlgorithmFailure(code="RBP_ALL_CHANNELS_UNAVAILABLE", message="所有选定导联均不可用",
                                     detail={"channels": failures})
                    if all_failed else None
                )
                evidence = {
                    "source_quality": source_quality,
                    "spectral_evidence": spectral_evidence,
                    "extensions": {
                        "channel_failures": {"by_channel": failures},
                        "channel_order": {"channels": list(inputs.channels)},
                        "channel_warnings": {"by_channel": warnings},
                        "channel_quality": {"by_channel": channel_quality},
                        "preprocessing": provenance,
                    },
                    "calculation_trace": {
                        "bands": band_names, "window_s": frame.window_end_s - frame.window_start_s,
                        "montage_channel_order": list(inputs.channels), "band_powers_uv2": band_powers,
                        "denominator_uv2": {ch: sum(p.values()) for ch, p in band_powers.items()},
                    },
                }
                windows[global_w] = StructuredSeriesWindow.model_construct(
                    start_sample=frame_bounds[global_w][0],
                    end_sample=frame_bounds[global_w][1],
                    start_s=frame.window_start_s, end_s=frame.window_end_s,
                    state="Unavailable" if all_failed else frame.state,
                    quality=quality, failure=failure, evidence=evidence, provenance=provenance,
                )
                per_window_failures[global_w] = failures
            if inputs.execution_context is not None and hasattr(inputs.execution_context, "advance_completed"):
                inputs.execution_context.advance_completed(chunk.stop_index - chunk.start_index)

        final_windows = [w for w in windows if w is not None]
        return AlgorithmStructuredSeriesResult(
            output_kind="algorithm_group", channel_order=list(inputs.channels),
            axes={"time_s": np.asarray([frame.time_s for frame in frames], dtype=float),
                  "channel_index": np.arange(n_channels, dtype=float)},
            axis_units={"time_s": "s", "channel_index": "index"},
            arrays=arrays, array_units=_rbp_array_units(), windows=final_windows,
            requested_range={"start_s": config.start_s, "end_s": config.end_s},
            actual_range={"start_s": frames[0].window_start_s, "end_s": frames[-1].window_end_s},
            quality="clean" if all(w.quality == "clean" for w in final_windows) else "partial",
            compact_spectral_window_evidence=True,
            evidence={"extensions": {
                "channel_order": {"channels": list(inputs.channels)},
                "window_channel_failures": {"by_window": per_window_failures},
            }, "calculation_trace": {"bands": band_names, "window_s": window_s, "step_s": step_s}},
        )


def _rbp_array_units() -> dict[str, str]:
    return {output: "ratio" if output == band else "uV^2"
            for band, *_ in RBP_BANDS for output in (band, f"{band}_absolute_power")}
