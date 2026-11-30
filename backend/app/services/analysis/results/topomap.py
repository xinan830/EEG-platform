"""Backend-owned, deterministic spatial projection for existing EEG results."""

from __future__ import annotations

import math
import logging
from time import perf_counter
from typing import Any

import numpy as np

from app.models.topomap import TopomapField, TopomapGrid, TopomapPoint, TopomapResponse
from app.services.analysis.results.psd_summary import normalize_window_axes, psd_summary_topomap_payload
from app.services.analysis.results.topomap_context import DynamicTopomapContextError, resolve_dynamic_signal_provenance
from app.services.analysis.results.result_scalar_inputs import (
    RESULT_SCALAR_ADAPTERS, ResultScalarInput,
    ResultProjectionUnavailable, resolve_rbp_field_ids,
)

logger = logging.getLogger("brain_platform.topomap")

_IDW_GEOMETRY_CACHE: dict[
    tuple[int, float, tuple[tuple[float, float], ...]],
    tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
] = {}


class TopomapService:
    """Project saved dynamic PSD or RBP results without rerunning the algorithm."""

    GRID_SIZE = 65
    ELECTRODE_BOUNDARY = 0.92
    HEAD_RADIUS = 1.0
    MINIMUM_POINTS = 3

    def __init__(self, result_service: Any, run_queue: Any, dynamic_window_service: Any | None = None):
        self.result_service = result_service
        self.run_queue = run_queue
        self.dynamic_window_service = dynamic_window_service
        self.adapters = RESULT_SCALAR_ADAPTERS

    def build_rbp_window(
        self,
        run_id: str,
        *,
        cursor_sample: int | None = None,
        cursor_s: float | None = None,
        field_ids: list[str] | None = None,
        request_id: str | None = None,
    ) -> TopomapResponse:
        run = self.run_queue.get(run_id)
        algorithm_id = str((run.config or {}).get("algorithm_id", ""))
        adapter = self.adapters.get(algorithm_id)
        if adapter is None:
            raise ResultProjectionUnavailable("TOPOMAP_ALGORITHM_UNSUPPORTED", "当前算法没有注册地形图适配器。")
        power_type = "psd" if algorithm_id == "psd" else resolve_rbp_field_ids(field_ids)[0]
        preview = self.result_service.window_preview(
            run_id, cursor_sample=cursor_sample, cursor_s=cursor_s,
        )
        window = preview.get("window")
        recording = self.run_queue.recordings.require_recording(run.recording_id)
        sfreq = float(recording.sfreq)
        start_s = float((window or {}).get("start_sample", 0)) / sfreq if window else 0.0
        end_s = float((window or {}).get("end_sample", 0)) / sfreq if window else float(preview.get("cursor_s", 0.0))
        base = self._base(run_id, str(preview.get("recording_id") or run.recording_id),
                          str(preview.get("scientific_version") or run.scientific_version),
                          str(preview.get("implementation_version") or run.implementation_version), start_s, end_s,
                          power_type)
        if preview.get("status") != "available" or window is None:
            return TopomapResponse(**base, fields=[], failure={
                "code": "TOPOMAP_WINDOW_UNAVAILABLE",
                "message": "当前 RBP 窗口没有可用结果。",
                "detail": {"status": preview.get("status"), "reason_codes": preview.get("reason_codes", [])},
            })
        try:
            axis_metadata = preview.get("axis_metadata") or {}
            spatial_input = adapter.build_input(recording_id=run.recording_id,
                payload={"result": {"arrays": preview.get("arrays"), "array_units": preview.get("array_metadata"),
                                     "evidence": preview.get("evidence"), "provenance": preview.get("provenance"),
                                     "axes": normalize_window_axes(preview),
                                     "axis_units": {name: metadata.get("unit") for name, metadata in
                                                    axis_metadata.items() if isinstance(metadata, dict)},
                                     "quality": preview.get("quality")},
                         "channel_order": list(((run.result_summary or {}).get("structured") or {}).get("channel_order") or []),
                         "identity": {"scientific_version": preview.get("scientific_version"),
                                      "implementation_identity": preview.get("implementation_version")}},
                window_start_s=max(0.0, start_s), window_end_s=max(0.0, end_s),
                field_ids=field_ids)
        except ResultProjectionUnavailable as exc:
            return TopomapResponse(**base, fields=[], failure={
                "code": exc.code, "message": exc.message, "detail": exc.detail,
            })
        return self.project(run_id, spatial_input, run, request_id=request_id)

    def build_run_summary(self, run_id: str, *, field_ids: list[str] | None = None,
                          request_id: str | None = None) -> TopomapResponse:
        run = self.run_queue.get(run_id)
        algorithm_id = str((run.config or {}).get("algorithm_id", ""))
        if algorithm_id != "psd":
            raise ResultProjectionUnavailable("TOPOMAP_SUMMARY_UNSUPPORTED", "当前算法不支持整段汇总地形图。")
        adapter = self.adapters.get(algorithm_id)
        if adapter is None:
            raise ResultProjectionUnavailable("TOPOMAP_ALGORITHM_UNSUPPORTED", "当前算法没有注册地形图适配器。")
        summary = self.result_service.psd_summary(run_id)
        actual_range = summary.get("actual_range") or summary.get("requested_range") or {}
        start_s = float(actual_range.get("start_s", 0.0)) if isinstance(actual_range, dict) else 0.0
        end_s = float(actual_range.get("end_s", 0.0)) if isinstance(actual_range, dict) else 0.0
        base = self._base(run_id, str(summary.get("recording_id") or run.recording_id),
                          str(summary.get("scientific_version") or run.scientific_version),
                          str(summary.get("implementation_version") or run.implementation_version),
                          start_s, end_s, "psd")
        if summary.get("status") != "available":
            return TopomapResponse(**base, fields=[], failure={
                "code": "TOPOMAP_SUMMARY_UNAVAILABLE", "message": "当前 PSD 全段汇总没有可用结果。",
            })
        try:
            spatial_input = adapter.build_input(
                recording_id=run.recording_id, payload=psd_summary_topomap_payload(summary),
                window_start_s=max(0.0, start_s), window_end_s=max(0.0, end_s), field_ids=field_ids,
            )
        except ResultProjectionUnavailable as exc:
            return TopomapResponse(**base, fields=[], failure={
                "code": exc.code, "message": exc.message, "detail": exc.detail,
            })
        return self.project(run_id, spatial_input, run, request_id=request_id)

    def build_dynamic_window(self, window_id: str, *, project_id: str | None = None,
                             field_ids: list[str] | None = None,
                             request_id: str | None = None) -> TopomapResponse:
        started = perf_counter()
        if self.dynamic_window_service is None:
            raise ResultProjectionUnavailable("TOPOMAP_DYNAMIC_UNAVAILABLE", "当前后端未启用按需窗口地形图。")
        payload_started = perf_counter()
        payload = self.dynamic_window_service.get(window_id, project_id=project_id)
        payload_ms = (perf_counter() - payload_started) * 1000
        identity = payload.get("identity") or {}
        algorithm_id = str(identity.get("algorithm_id", ""))
        adapter = self.adapters.get(algorithm_id)
        if adapter is None:
            raise ResultProjectionUnavailable("TOPOMAP_ALGORITHM_UNSUPPORTED", "当前算法没有注册地形图适配器。")
        plan = payload.get("plan") or payload.get("range") or {}
        if payload.get("state") != "ready" or not payload.get("result"):
            power_type = "psd" if algorithm_id == "psd" else resolve_rbp_field_ids(field_ids)[0]
            return TopomapResponse(**self._base(
                window_id, str(identity.get("recording_id", "")),
                str(identity.get("scientific_version", "unknown")),
                str(identity.get("implementation_identity", "unknown")),
                float(plan.get("start_s", 0.0)), float(plan.get("end_s", 0.0)), power_type),
                fields=[], failure={"code": "TOPOMAP_WINDOW_UNAVAILABLE", "message": "当前按需窗口没有可用结果。"})
        input_started = perf_counter()
        spatial_input = adapter.build_input(
            recording_id=str(identity.get("recording_id", "")), payload=payload,
            window_start_s=float(plan.get("start_s", 0.0)), window_end_s=float(plan.get("end_s", 0.0)),
            field_ids=field_ids,
        )
        input_ms = (perf_counter() - input_started) * 1000
        context_started = perf_counter()
        try:
            signal_provenance = resolve_dynamic_signal_provenance(payload, spatial_input.channel_order)
        except DynamicTopomapContextError as exc:
            raise ResultProjectionUnavailable("TOPOMAP_SOURCE_CONTEXT_INVALID", str(exc)) from exc
        context_ms = (perf_counter() - context_started) * 1000
        self._log_stage(
            request_id=request_id, window_id=window_id, stage="signal_provenance",
            total_ms=context_ms,
        )
        response = self.project(window_id, spatial_input,
            signal_provenance=signal_provenance, request_id=request_id)
        self._log_stage(
            request_id=request_id, window_id=window_id, stage="dynamic_window_total",
            payload_ms=payload_ms, input_ms=input_ms, context_ms=context_ms,
            build_ms=(perf_counter() - started) * 1000 - payload_ms - input_ms - context_ms,
            total_ms=(perf_counter() - started) * 1000,
        )
        return response

    def _base(self, run_id: str, recording_id: str, algorithm_version: str,
              implementation_version: str, start_s: float, end_s: float,
              power_type: str = "relative") -> dict[str, object]:
        return {"run_id": run_id, "recording_id": recording_id,
            "window_start_s": max(0.0, start_s), "window_end_s": max(0.0, end_s),
            "status": "unavailable", "algorithm_version": algorithm_version,
            "implementation_version": implementation_version, "coordinate_source": "montage_position_snapshot",
            "coordinate_frame": "mri", "coordinate_unit": "m"}

    def project(self, run_id: str, spatial_input: ResultScalarInput, run: Any | None = None,
                request_id: str | None = None,
                signal_provenance: dict[str, object] | None = None) -> TopomapResponse:
        base = self._base(run_id, spatial_input.recording_id, spatial_input.algorithm_version,
                          spatial_input.implementation_version, spatial_input.window_start_s, spatial_input.window_end_s,
                          spatial_input.power_type)
        if spatial_input.unavailable:
            fields = [TopomapField(field_id=band, unit=spatial_input.units_by_band[band],
                **{"label": band, **(spatial_input.metadata_by_field or {}).get(band, {})}, points=[],
                status="unavailable", failure=spatial_input.unavailable)
                for band in spatial_input.values_by_band]
            return TopomapResponse(**{**base, "status": "unavailable", "fields": fields,
                "failure": spatial_input.unavailable, "provenance": {"power_type": spatial_input.power_type}})
        provenance_started = perf_counter()
        signal_provenance = signal_provenance if signal_provenance is not None else self._signal_provenance(run)
        self._log_stage(
            request_id=request_id, window_id=run_id, stage="signal_provenance",
            total_ms=(perf_counter() - provenance_started) * 1000,
        )
        formulas = {str(item.get("name")): item for item in signal_provenance.get("formulas", [])
                    if isinstance(item, dict) and item.get("name")}
        fields = []
        for band_id, values in spatial_input.values_by_band.items():
            if failure := (spatial_input.failures_by_field or {}).get(band_id):
                metadata = dict((spatial_input.metadata_by_field or {}).get(band_id, {}))
                label = str(metadata.pop("label", band_id))
                field_provenance = {
                    **(spatial_input.provenance or {}),
                    **(spatial_input.provenance_by_field or {}).get(band_id, {}),
                }
                fields.append(TopomapField(
                    field_id=band_id, label=label, unit=spatial_input.units_by_band[band_id],
                    **metadata, points=[], status="unavailable", included_channels=[], excluded_channels=[],
                    failure=failure, provenance=field_provenance,
                ))
                continue
            started = perf_counter()
            field_provenance = {
                **(spatial_input.provenance or {}),
                **(spatial_input.provenance_by_field or {}).get(band_id, {}),
            }
            band = self._build_band(band_id, spatial_input.units_by_band.get(band_id, "ratio"), values,
                spatial_input.channel_order, formulas, signal_provenance.get("map_positions") or {},
                field_provenance, (spatial_input.metadata_by_field or {}).get(band_id, {}),
                spatial_input.quality_by_channel or {})
            grid_cells = band.grid.width * band.grid.height if band.grid is not None else 0
            logger.info(
                "topomap_interpolation_perf request_id=%s result_id=%s recording_id=%s field_id=%s "
                "channel_count=%d grid_cells=%d elapsed_ms=%.1f",
                request_id or "unknown", run_id, spatial_input.recording_id,
                band_id, len(spatial_input.channel_order), grid_cells, (perf_counter() - started) * 1000,
            )
            fields.append(band)
        status = "ready" if any(field.status == "ready" for field in fields) else "unavailable"
        failure = None if fields else {"code": "TOPOMAP_FIELDS_MISSING", "message": "当前窗口没有逐通道空间字段。"}
        return TopomapResponse(**{**base, "status": status, "fields": fields, "failure": failure,
            "provenance": {"field_ids": list(spatial_input.values_by_band), "power_type": spatial_input.power_type,
                "coordinate_source": "montage_position_snapshot",
                "montage_id": signal_provenance.get("montage_id"),
                "montage_revision": signal_provenance.get("montage_revision"),
                "montage_fingerprint": signal_provenance.get("montage_fingerprint"),
                "snapshot_sha256": signal_provenance.get("snapshot_sha256")}})

    @staticmethod
    def _log_stage(*, request_id: str | None, window_id: str, stage: str,
                   payload_ms: float | None = None, input_ms: float | None = None,
                   context_ms: float | None = None, build_ms: float | None = None,
                   total_ms: float | None = None) -> None:
        fields = [f"request_id={request_id or 'unknown'}", f"window_id={window_id}", f"stage={stage}"]
        for name, value in (("payload_ms", payload_ms), ("input_ms", input_ms),
                            ("context_ms", context_ms), ("build_ms", build_ms),
                            ("total_ms", total_ms)):
            if value is not None:
                fields.append(f"{name}={value:.1f}")
        logger.info("topomap_stage_perf %s", " ".join(fields))

    def _build_band(self, band_id: str, unit: str, values: list[object], channels: list[str],
                    formulas: dict[str, dict[str, object]], map_positions: dict[str, dict[str, object]],
                    provenance: dict[str, object], metadata: dict[str, object],
                    quality_by_channel: dict[str, dict[str, object]]) -> TopomapField:
        field_metadata = dict(metadata)
        label = str(field_metadata.pop("label", band_id))
        points, usable = self._build_points(channels, values, formulas, map_positions, quality_by_channel)
        included = [item.channel for item in points if item.status == "included"]
        excluded = [item.channel for item in points if item.status == "excluded"]
        if len(usable) < self.MINIMUM_POINTS:
            return TopomapField(field_id=band_id, label=label, unit=unit, **field_metadata, points=points, status="unavailable",
                included_channels=included, excluded_channels=excluded, failure={
                    "code": "TOPOMAP_INSUFFICIENT_POINTS",
                    "message": f"当前频段只有 {len(usable)} 个空间有效导联，至少需要 {self.MINIMUM_POINTS} 个。",
                }, provenance={**provenance, "minimum_points": self.MINIMUM_POINTS})
        grid = self._interpolate(usable)
        return TopomapField(field_id=band_id, label=label, unit=unit, **field_metadata, points=points, grid=grid, status="ready",
            included_channels=included, excluded_channels=excluded,
            provenance={**provenance, "metric_unit": unit, "interpolation": grid.method,
                "head_radius": self.HEAD_RADIUS, "minimum_points": self.MINIMUM_POINTS})

    def _signal_provenance(self, run: Any) -> dict[str, object]:
        recording = self.run_queue.recordings.require_recording(run.recording_id)
        montage_id = (run.config or {}).get("analysis_montage_id")
        if montage_id:
            recording = self.run_queue.recordings.select_analysis_montage(recording, str(montage_id))
        provenance = self.run_queue.recordings.analysis_signal_provenance(recording)
        return provenance

    def _build_points(
        self,
        channels: list[str],
        values: list[object],
        formulas: dict[str, dict[str, object]],
        map_positions: dict[str, dict[str, object]],
        quality_by_channel: dict[str, dict[str, object]] | None = None,
    ) -> tuple[list[TopomapPoint], list[tuple[str, float, float, float]]]:
        labels = []
        for channel in channels:
            formula = formulas.get(channel)
            if formula is None:
                labels.append(channel)
            elif str(formula.get("negative_kind", "")) in {"originalhardwarereference", "mean"}:
                labels.append(str(formula.get("positive", channel)))
            else:
                labels.append("")
        points: list[TopomapPoint] = []
        usable: list[tuple[str, float, float, float]] = []
        coordinates: set[tuple[float, float]] = set()
        for index, (channel, label) in enumerate(zip(channels, labels, strict=True)):
            value = values[index] if index < len(values) else None
            location = map_positions.get(label) if label else None
            reason = None
            x = y = None
            numeric = float(value) if isinstance(value, (int, float)) and math.isfinite(float(value)) else None
            quality = quality_by_channel.get(channel, {})
            quality_status = str(quality.get("status") or "unknown")
            quality_reasons = [str(item) for item in quality.get("reasons", [])]
            if not label:
                reason = "bipolar_or_derived_output_has_no_spatial_rule"
            elif not location or location.get("status") != "available":
                reason = "electrode_location_unavailable"
            elif location.get("enabled") is False:
                reason = "channel_not_enabled"
            elif numeric is None:
                reason = "channel_value_unavailable"
            elif quality_by_channel is not None and quality_status == "unavailable":
                reason = quality_reasons[0] if quality_reasons else "channel_quality_unavailable"
            else:
                x, y = float(location["x"]), float(location["y"])
                key = (round(x, 12), round(y, 12))
                if key in coordinates:
                    reason = "duplicate_spatial_coordinate"
                elif math.hypot(x, y) > self.ELECTRODE_BOUNDARY:
                    reason = "coordinate_outside_head_boundary"
                else:
                    coordinates.add(key)
            if reason:
                points.append(TopomapPoint(channel=channel, electrode_label=label or None, x=x, y=y,
                    value=numeric, status="excluded", reason=reason,
                    quality_status=quality_status, quality_reasons=quality_reasons))
            else:
                points.append(TopomapPoint(channel=channel, electrode_label=label, x=x, y=y,
                    value=numeric, status="included", quality_status=quality_status,
                    quality_reasons=quality_reasons))
                usable.append((channel, x, y, numeric))
        return points, usable

    @staticmethod
    def _cached_idw_geometry(
        grid_size: int,
        head_radius: float,
        coords_key: tuple[tuple[float, float], ...],
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        axis = np.linspace(-head_radius, head_radius, grid_size)
        locations = np.asarray(coords_key, dtype=float)
        grid_x, grid_y = np.meshgrid(axis, axis)
        grid_points = np.column_stack((grid_x.ravel(), grid_y.ravel()))
        distances = np.linalg.norm(grid_points[:, None, :] - locations[None, :, :], axis=2)
        exact = distances < 1e-12
        weights = 1 / np.maximum(distances, 1e-12) ** 2
        weights_norm = weights / weights.sum(axis=1, keepdims=True)
        exact_any = exact.any(axis=1)
        exact_index = np.argmax(exact, axis=1)
        inside = np.hypot(grid_points[:, 0], grid_points[:, 1]) <= head_radius
        return weights_norm, exact_any, exact_index, inside

    def _interpolate(self, points: list[tuple[str, float, float, float]]) -> TopomapGrid:
        coords_key = tuple((x, y) for _, x, y, _ in points)
        cache_key = (self.GRID_SIZE, self.HEAD_RADIUS, coords_key)
        cached = _IDW_GEOMETRY_CACHE.get(cache_key)
        if cached is None:
            if len(_IDW_GEOMETRY_CACHE) >= 32:
                _IDW_GEOMETRY_CACHE.clear()
            cached = self._cached_idw_geometry(self.GRID_SIZE, self.HEAD_RADIUS, coords_key)
            _IDW_GEOMETRY_CACHE[cache_key] = cached
        weights_norm, exact_any, exact_index, inside = cached
        samples = np.asarray([value for _, _, _, value in points], dtype=float)
        interpolated = weights_norm @ samples
        values_flat = np.where(exact_any, samples[exact_index], interpolated).tolist()
        values = [
            [float(values_flat[index]) if inside[index] else None
             for index in range(row * self.GRID_SIZE, (row + 1) * self.GRID_SIZE)]
            for row in range(self.GRID_SIZE)
        ]
        return TopomapGrid(method="inverse_distance_weighted_v1", width=self.GRID_SIZE, height=self.GRID_SIZE,
            x_min=-self.HEAD_RADIUS, x_max=self.HEAD_RADIUS, y_min=-self.HEAD_RADIUS, y_max=self.HEAD_RADIUS,
            head_radius=self.HEAD_RADIUS, values=values)
