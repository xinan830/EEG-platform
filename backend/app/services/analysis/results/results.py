"""Read-only result views and reproducible, artifact-verified exports."""

from __future__ import annotations

import csv
import io
import json
import threading
import zipfile
from collections import OrderedDict
from pathlib import Path

import numpy as np

from app.models.run import AnalysisRun
from app.services.analysis.runs.artifacts import ArtifactIntegrityError, WindowIndexUnavailable
from app.algorithm_runtime.window_evidence import decode_window_evidence
from app.core.recording_time import cursor_sample_from_seconds
from app.models.result_window import SavedResultWindow, WindowSelection
from app.services.analysis.results.result_window_index import SavedWindowIndex
from app.services.analysis.results.analysis_provenance import build_window_preview_snapshot, serialize_analysis_run
from app.services.analysis.results.current_algorithm_result import require_current_result
from app.algorithm_runtime.availability import require_active_algorithm
from app.services.analysis.results.psd_summary import build_psd_run_summary_streaming
from app.services.analysis.results.structured_pages import structured_preview_page
from app.services.analysis.runs.run_queue import PersistentRunQueue
from app.services.workspace.validations import ValidationService


class ResultExportUnavailable(ValueError):
    """Raised when a Run is not a complete, exportable scientific result."""


class ResultService:
    EXPORT_SCHEMA_VERSION = "research-result-export-v1"

    def __init__(self, runs: PersistentRunQueue, validations: ValidationService):
        self.runs, self.validations = runs, validations
        self._run_cache_lock = threading.Lock()
        self._completed_run_cache: OrderedDict[str, tuple[str, AnalysisRun]] = OrderedDict()

    def get_run_cached(self, run_id: str) -> AnalysisRun:
        """Reuse parsed completed-run metadata across paged reads when DB stamp is unchanged."""
        repo = self.runs.repository
        stamp_fn = getattr(repo, "get_status_stamp", None)
        stamp = stamp_fn(run_id) if callable(stamp_fn) else None
        if stamp is not None and stamp[0] == "completed":
            with self._run_cache_lock:
                cached = self._completed_run_cache.get(run_id)
                if cached is not None and cached[0] == stamp[1]:
                    self._completed_run_cache.move_to_end(run_id)
                    return cached[1]
        run = self.runs.get(run_id)
        if run.status.value == "completed":
            with self._run_cache_lock:
                self._completed_run_cache[run_id] = (run.updated_at, run)
                self._completed_run_cache.move_to_end(run_id)
                while len(self._completed_run_cache) > 4:
                    self._completed_run_cache.popitem(last=False)
        return run

    def view(self, run_id: str) -> dict[str, object]:
        run = self.runs.get(run_id)
        require_active_algorithm(run)
        artifacts = self.runs.list_artifacts(run_id)
        return {
            "run": serialize_analysis_run(run, algorithm_registry=self.runs.algorithm_runtime_registry),
            "artifacts": [item.model_dump(mode="json") for item in artifacts],
            "data_classification": {"measured_data": False, "algorithm_output": True, "clinical_interpretation": False},
        }

    def structured_preview(self, run_id: str, *, max_cells: int = 100_000) -> dict[str, object]:
        """Return a bounded, backend-produced preview of a structured artifact."""
        if max_cells <= 0 or max_cells > 1_000_000:
            raise ValueError("preview cell limit is outside the allowed range")
        run = self.runs.get(run_id)
        summary = run.result_summary or {}
        require_current_result(run)
        structured = summary.get("structured")
        if not isinstance(structured, dict):
            raise ValueError("run does not contain a structured result")
        artifacts = self.runs.list_artifacts(run_id)
        if not artifacts:
            raise KeyError(run_id)
        artifact = artifacts[0]
        arrays = self.runs.base.artifacts.read_npz(artifact)
        numeric_names = [name for name, value in arrays.items()
                         if name != "window_evidence_json" and not name.startswith("__")
                         and np.issubdtype(np.asarray(value).dtype, np.number)]
        numeric_cells = sum(int(np.asarray(arrays[name]).size) for name in numeric_names)
        if numeric_cells > max_cells:
            raise ValueError("structured preview exceeds the requested cell limit")

        preview_arrays = {
            name: self._json_values(arrays[name])
            for name in numeric_names
            if not name.startswith("axis_")
        }
        axes = {
            name: self._json_values(arrays[metadata["array_key"]])
            for name, metadata in (structured.get("axes") or {}).items()
            if metadata.get("array_key") in arrays
        }
        windows = structured.get("windows", [])
        window_evidence = arrays.get("window_evidence_json")
        if window_evidence is None and isinstance(windows, list) and windows:
            evidence_items = []
            for row in self.runs.base.artifacts.iter_windows(artifact, 0, len(windows)):
                evidence_blob = row.get("window_evidence_json")
                if evidence_blob is not None:
                    evidence_items.extend(decode_window_evidence(
                        evidence_blob, row.get("__window_evidence_psd"),
                    ))
            window_evidence = evidence_items
        if window_evidence is not None and isinstance(windows, list):
            evidence_items = (window_evidence if isinstance(window_evidence, list)
                              else decode_window_evidence(
                                  window_evidence, arrays.get("__window_evidence_psd"),
                              ))
            if isinstance(evidence_items, list) and len(evidence_items) == len(windows):
                windows = [
                    {**window, "evidence": evidence}
                    for window, evidence in zip(windows, evidence_items, strict=True)
                ]
        return {
            "run_id": run.run_id,
            "artifact": artifact.model_dump(mode="json"),
            "output": structured.get("output"),
            "channel_order": structured.get("channel_order", []),
            "requested_range": structured.get("requested_range"),
            "actual_range": structured.get("actual_range"),
            "axes": axes,
            "axis_metadata": structured.get("axes", {}),
            "arrays": preview_arrays,
            "array_metadata": structured.get("arrays", {}),
            "windows": windows,
            "window_state_counts": structured.get("window_state_counts", {}),
            "quality": structured.get("quality"),
            "spectral_evidence": structured.get("spectral_evidence", {}),
            "calculation_trace": structured.get("calculation_trace", {}),
            "failure": structured.get("failure"),
            "official": structured.get("official", {}),
            "scientific_version": run.scientific_version,
            "implementation_version": run.implementation_version,
        }

    def structured_preview_page(
        self,
        run_id: str,
        *,
        start_window: int = 0,
        max_cells: int = 100_000,
        evidence_mode: str = "full",
        array_keys: list[str] | None = None,
    ):
        return structured_preview_page(
            self,
            run_id,
            start_window=start_window,
            max_cells=max_cells,
            evidence_mode=evidence_mode,
            array_keys=array_keys,
        )

    def window_preview(
        self,
        run_id: str,
        *,
        cursor_sample: int | None = None,
        cursor_s: float | None = None,
    ) -> dict[str, object]:
        """Return one saved dynamic result window; never recompute or read EEG."""
        if (cursor_sample is None) == (cursor_s is None):
            raise ValueError("provide exactly one cursor coordinate")
        run = self.runs.get(run_id)
        structured = (run.result_summary or {}).get("structured")
        require_current_result(run)
        if not isinstance(structured, dict) or not isinstance(structured.get("windows"), list):
            raise ValueError("run does not contain saved dynamic windows")
        recording = self.runs.recordings.require_recording(run.recording_id)
        duration_samples = int(round(float(recording.duration_s) * float(recording.sfreq)))
        resolved_sample = cursor_sample
        if resolved_sample is None:
            resolved_sample = cursor_sample_from_seconds(float(cursor_s), int(round(recording.sfreq)), duration_samples)
        windows = [self._saved_window(item, index) for index, item in enumerate(structured["windows"])]
        selection = SavedWindowIndex(duration_samples, windows).select(resolved_sample)
        response = self._window_selection_response(run, selection, structured, float(recording.sfreq))
        if selection.window is None:
            return response
        artifacts = self.runs.list_artifacts(run_id)
        if not artifacts:
            raise KeyError(run_id)
        artifact = artifacts[0]
        arrays = self.runs.base.artifacts.read_window(artifact, selection.window.window_index)
        axes = self.runs.base.artifacts.read_window_axes(artifact)
        response["artifact"] = artifact.model_dump(mode="json")
        axis_keys = {
            metadata["array_key"]
            for metadata in (structured.get("axes") or {}).values()
        }
        response["axes"] = {
            name: self._json_values(value) for name, value in axes.items()
            if name in axis_keys
        }
        response["arrays"] = {
            name: self._json_values(value) for name, value in arrays.items()
            if name != "window_evidence_json" and not name.startswith("__")
        }
        response["array_metadata"] = structured.get("arrays", {})
        response["axis_metadata"] = structured.get("axes", {})
        evidence_blob = arrays.get("window_evidence_json")
        evidence_psd = arrays.get("__window_evidence_psd")
        if evidence_blob is None:
            evidence_blob = axes.get("window_evidence_json")
            evidence_psd = axes.get("__window_evidence_psd")
        if evidence_blob is not None:
            evidence_items = decode_window_evidence(
                evidence_blob, evidence_psd,
            )
            evidence_index = selection.window.window_index if len(evidence_items) > 1 else 0
            if evidence_index < len(evidence_items):
                response["evidence"] = evidence_items[evidence_index]
        response["execution_snapshot"] = build_window_preview_snapshot(
            run, selection, response, algorithm_registry=self.runs.algorithm_runtime_registry,
        )
        return response

    def psd_summary(self, run_id: str) -> dict[str, object]:
        """Return a backend-aggregated PSD spectrum across all valid windows of a saved Run."""
        run = self.runs.get(run_id)
        summary = run.result_summary or {}
        require_current_result(run)
        structured = summary.get("structured")
        if not isinstance(structured, dict):
            raise ValueError("run does not contain a structured result")
        artifacts = self.runs.list_artifacts(run_id)
        if not artifacts:
            raise KeyError(run_id)
        return build_psd_run_summary_streaming(run, artifacts[0], self.runs.base.artifacts, structured)

    @staticmethod
    def _saved_window(raw: object, index: int) -> SavedResultWindow:
        if not isinstance(raw, dict):
            raise ValueError("saved dynamic window metadata is malformed")
        failure = raw.get("failure") or {}
        state = str(raw.get("state", "Unavailable"))
        quality = str(raw.get("quality", "unavailable")).lower()
        usable = state not in {"Rejected", "Unavailable"} and quality not in {"rejected", "unavailable", "failed"}
        reason = str(failure.get("code") or quality or "WINDOW_UNAVAILABLE")
        return SavedResultWindow(
            window_id=str(raw.get("window_id") or f"window-{index}"),
            window_index=index,
            start_sample=int(raw["start_sample"]),
            end_sample=int(raw["end_sample"]),
            window_state="Partial" if state == "Partial" else "Complete",
            quality_status="valid" if usable else ("rejected" if state == "Rejected" else "unavailable"),
            reason_codes=() if usable else (reason,),
            provenance=raw.get("provenance") if isinstance(raw.get("provenance"), dict) else None,
        )

    @staticmethod
    def _window_selection_response(
        run: AnalysisRun,
        selection: WindowSelection,
        structured: dict[str, object],
        sampling_rate_hz: float,
    ) -> dict[str, object]:
        window = selection.window
        window_start_s = window.start_sample / sampling_rate_hz if window is not None else None
        window_end_s = window.end_sample / sampling_rate_hz if window is not None else None
        return {
            "run_id": run.run_id,
            "recording_id": run.recording_id,
            "cursor_sample": selection.cursor_sample,
            "cursor_s": selection.cursor_sample / sampling_rate_hz,
            "status": selection.status,
            "reason_codes": list(selection.reason_codes),
            "window": window.model_dump(mode="json") if window else None,
            "window_start_s": window_start_s,
            "window_end_s": window_end_s,
            "channel_order": structured.get("channel_order", []),
            "has_uncovered_tail": selection.has_uncovered_tail,
            "output": structured.get("output"),
            "quality": structured.get("quality"),
            "scientific_version": run.scientific_version,
            "implementation_version": run.implementation_version,
        }

    @staticmethod
    def _json_values(value: np.ndarray) -> object:
        try:
            array = np.asarray(value, dtype=float)
        except (TypeError, ValueError) as exc:
            raise ValueError("result artifact contains non-numeric values") from exc
        if array.ndim == 0:
            scalar = array.item()
            return float(scalar) if np.isfinite(scalar) else None
        finite = np.isfinite(array)
        if finite.all():
            return array.tolist()
        if array.ndim >= 2:
            axes = tuple(range(1, array.ndim))
            row_all_finite = finite.all(axis=axes)
            row_all_nan = (~finite).all(axis=axes)
            none_template = np.full(array.shape[1:], None, dtype=object).tolist()
            out: list[object] = []
            for i in range(array.shape[0]):
                if row_all_finite[i]:
                    out.append(array[i].tolist())
                elif row_all_nan[i]:
                    out.append(none_template)
                else:
                    obj = array[i].astype(object)
                    obj[~finite[i]] = None
                    out.append(obj.tolist())
            return out
        obj = array.astype(object)
        obj[~finite] = None
        return obj.tolist()

    def export(self, run_id: str, validation_id: str | None = None) -> bytes:
        run = self.runs.get(run_id)
        require_current_result(run)
        # A queued/running Run is not stable enough to export. Terminal
        # failures and quality-gated results remain exportable as historical
        # evidence with their structured null/error state.
        if run.status.value in {"queued", "running"}:
            raise ResultExportUnavailable(
                f"完整结果尚未就绪：运行状态为 {run.status.value}。"
            )
        if run.status.value == "completed" and run.analysis_type == "official_algorithm" and run.config.get("mode") == "dynamic":
            provenance = (run.result_summary or {}).get("execution_provenance")
            if not isinstance(provenance, dict):
                raise ResultExportUnavailable("动态结果的溯源结构不可验证，不能导出。")
            coverage = provenance.get("coverage")
            if not isinstance(coverage, dict) or coverage.get("state") != "complete":
                raise ResultExportUnavailable("完整结果尚未通过动态窗口覆盖校验。")
            try:
                planned = int(coverage["planned_windows"])
                terminal = int(coverage["terminal_windows"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ResultExportUnavailable("动态结果缺少可验证的窗口覆盖信息。") from exc
            if planned < 0 or terminal != planned:
                raise ResultExportUnavailable("动态结果的窗口覆盖不完整，不能导出。")
        artifacts = self.runs.list_artifacts(run_id)
        validation = self.validations.report(validation_id) if validation_id else None
        manifest = self._manifest(run, artifacts, validation_id)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", self._json(manifest))
            archive.writestr("result.json", self._json(self.view(run_id)))
            archive.writestr("summary.csv", self._csv(run))
            if validation is not None:
                archive.writestr("validation-report.json", self._json(validation))
            for artifact in artifacts:
                arrays = self.runs.base.artifacts.read_npz(artifact)
                target = io.BytesIO()
                np.savez_compressed(target, **arrays)
                archive.writestr(f"artifacts/{artifact.artifact_id}.npz", target.getvalue())
        return stream.getvalue()

    def _manifest(self, run: AnalysisRun, artifacts, validation_id: str | None) -> dict[str, object]:
        return {
            "schema_version": self.EXPORT_SCHEMA_VERSION,
            "scope": "research_output_not_clinical_conclusion",
            "run_id": run.run_id,
            "recording_id": run.recording_id,
            "analysis_type": run.analysis_type,
            "execution_mode": run.execution_mode,
            "status": run.status.value,
            "scientific_version": run.scientific_version,
            "implementation_version": run.implementation_version,
            "definition_id": run.definition_id,
            "definition_version": run.definition_version,
            "config_sha256": run.config_sha256,
            "cache_key": run.cache_key,
            "requested_range": run.requested_range,
            "actual_range": run.actual_range,
            "channels": list((run.channel_mapping or {}).get("channels") or ()),
            "formulas": ((run.channel_mapping or {}).get("signal_source") or {}).get("formulas"),
            "confirmation_source": ((run.channel_mapping or {}).get("signal_source") or {}).get("snapshot_source"),
            "reference": run.reference,
            "filters": run.filters,
            "window": run.window,
            "quality_rules": run.quality_rules,
            "quality_or_error": run.error.model_dump(mode="json") if run.error else None,
            "validation_id": validation_id,
            "artifacts": [{"artifact_id": item.artifact_id, "sha256": item.sha256, "unit": item.unit, "shape": item.shape} for item in artifacts],
        }

    @staticmethod
    def _json(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)

    @staticmethod
    def _csv(run: AnalysisRun) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["field", "value"])
        writer.writerow(["run_id", run.run_id])
        writer.writerow(["status", run.status.value])
        for key, value in (run.result_summary or {}).items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                writer.writerow([key, "" if value is None else value])
        return buffer.getvalue()
