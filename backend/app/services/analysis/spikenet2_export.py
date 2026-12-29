"""De-identified JSON and CSV export builders for SpikeNet2 candidate versions."""

from __future__ import annotations

import csv
import io
from typing import Any

from app.models.spikenet2_ied import (
    SpikeNet2CandidateEventDto,
    SpikeNet2ExportMetadataDto,
    SpikeNet2ExportResponse,
)


def build_spikenet2_export_response(
    *,
    run: dict[str, Any],
    version: dict[str, Any],
    events: list[dict[str, Any]],
    total_candidates: int,
    filtered_count: int,
    display_min_score: float | None,
    include_free_notes: bool = False,
) -> SpikeNet2ExportResponse:
    """Build de-identified export payload; strips free notes by default and omits paths/identity."""
    sanitized_items = [
        SpikeNet2CandidateEventDto(
            event_id=ev["event_id"],
            version_id=ev["version_id"],
            run_id=ev["run_id"],
            span_start_s=ev["span_start_s"],
            span_end_s=ev["span_end_s"],
            representative_time_s=ev["representative_time_s"],
            representative_window_index=ev["representative_window_index"],
            peak_score=ev["peak_score"],
            window_count=ev["window_count"],
            review_status=ev["review_status"],
            review_revision=ev["review_revision"],
            note=ev["note"] if include_free_notes else None,
        )
        for ev in events
    ]
    meta = SpikeNet2ExportMetadataDto(
        recording_id=run["recording_id"],
        run_id=run["run_id"],
        candidate_version_id=version["version_id"],
        rules_version=version["rules_version"],
        contract_version=run["contract_version"],
        model_version=run.get("model_version") or "unknown",
        onnx_sha256=run.get("onnx_sha256") or "",
        inference_key=run.get("inference_key") or "",
        quality_mask_version=run["quality_mask_version"],
        generation_threshold=float(version["generation_threshold"]),
        merge_gap_s=float(version["merge_gap_s"]),
        max_suppressed_channels=int(version["max_suppressed_channels"]),
        display_min_score=display_min_score,
        time_unit="s",
        valid_coverage_s=version["valid_coverage_s"],
        valid_coverage_min=version.get("valid_coverage_min"),
        excluded_reasons=dict(run.get("excluded_reasons") or {}),
        include_free_notes=include_free_notes,
        include_paths_or_identity=False,
    )
    return SpikeNet2ExportResponse(
        metadata=meta,
        total_candidates=total_candidates,
        filtered_count=filtered_count,
        confirmed_count=int(version.get("confirmed_count") or 0),
        excluded_count=int(version.get("excluded_count") or 0),
        items=sanitized_items,
    )


def render_spikenet2_export_csv(export_payload: SpikeNet2ExportResponse) -> str:
    """Render RFC-4180 CSV with UTF-8 BOM and explicit provenance/denominator metadata."""
    meta = export_payload.metadata
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(["# spikenet2_ied_export", "v1"])
    writer.writerow(["# recording_id", meta.recording_id])
    writer.writerow(["# run_id", meta.run_id])
    writer.writerow(["# candidate_version_id", meta.candidate_version_id])
    writer.writerow(["# rules_version", meta.rules_version])
    writer.writerow(["# contract_version", meta.contract_version])
    writer.writerow(["# model_version", meta.model_version])
    writer.writerow(["# onnx_sha256", meta.onnx_sha256])
    writer.writerow(["# inference_key", meta.inference_key])
    writer.writerow(["# quality_mask_version", meta.quality_mask_version])
    writer.writerow(["# generation_threshold", meta.generation_threshold])
    writer.writerow(["# merge_gap_s", meta.merge_gap_s])
    writer.writerow(["# max_suppressed_channels", meta.max_suppressed_channels])
    writer.writerow(["# display_min_score", "" if meta.display_min_score is None else meta.display_min_score])
    writer.writerow(["# time_unit", meta.time_unit])
    writer.writerow(["# valid_coverage_s", meta.valid_coverage_s])
    writer.writerow(["# valid_coverage_min", "" if meta.valid_coverage_min is None else meta.valid_coverage_min])
    writer.writerow(["# total_candidates", export_payload.total_candidates])
    writer.writerow(["# filtered_count", export_payload.filtered_count])
    writer.writerow(["# confirmed_count", export_payload.confirmed_count])
    writer.writerow(["# excluded_count", export_payload.excluded_count])
    writer.writerow(["# excluded_reasons", str(meta.excluded_reasons)])
    writer.writerow(["# include_free_notes", str(meta.include_free_notes).lower()])
    writer.writerow(["# include_paths_or_identity", "false"])

    headers = [
        "event_id", "span_start_s", "span_end_s", "representative_time_s",
        "representative_window_index", "peak_score", "window_count",
        "review_status", "review_revision",
    ]
    if meta.include_free_notes:
        headers.append("note")
    writer.writerow(headers)
    for item in export_payload.items:
        row = [
            item.event_id,
            f"{item.span_start_s:.6f}",
            f"{item.span_end_s:.6f}",
            f"{item.representative_time_s:.6f}",
            item.representative_window_index,
            f"{item.peak_score:.8f}",
            item.window_count,
            item.review_status,
            item.review_revision,
        ]
        if meta.include_free_notes:
            row.append(item.note or "")
        writer.writerow(row)
    return "\ufeff" + buf.getvalue()
