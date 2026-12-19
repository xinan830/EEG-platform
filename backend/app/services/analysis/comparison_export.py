"""Lossless CSV long-table and JSON provenance sidecar builder for A/B comparisons."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from typing import Any, Sequence

from app.core.provenance import implementation_version
from app.models.comparison import (
    COMPARISON_RULE_VERSION,
    ComparisonMetricResultDto,
    ComparisonSideSummaryDto,
)


def _format_num(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(float(value)) if isinstance(value, float) else str(value)
    return str(value)


def build_comparison_exports(
    *,
    comparison_id: str,
    side_a: ComparisonSideSummaryDto,
    side_b: ComparisonSideSummaryDto,
    metrics: Sequence[ComparisonMetricResultDto],
    subject_verification: str,
    overlap_notice: str | None,
) -> tuple[str, str, str]:
    """Return (csv_content, sidecar_json, export_sha256) without names, paths, or raw EEG."""
    pair_id = hashlib.sha256(
        json.dumps([side_a.model_dump(mode="json"), side_b.model_dump(mode="json")],
                   sort_keys=True, allow_nan=False).encode("utf-8")
    ).hexdigest()[:16]
    project_key = side_a.project_key or side_b.project_key or "anonymous_project"
    subject_key = side_a.subject_key or side_b.subject_key or "anonymous_subject"
    cond_label = f"{side_a.condition_label} vs {side_b.condition_label}"

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "project_key", "subject_key", "pair_id", "condition", "metric", "band",
        "region_or_channel", "a", "b", "delta", "unit", "direction", "status", "reason",
    ])
    for metric_dto in metrics:
        if not metric_dto.rows:
            writer.writerow([
                project_key, subject_key, pair_id, cond_label, metric_dto.metric,
                "", "", "", "", "", metric_dto.unit, metric_dto.direction,
                metric_dto.status, "; ".join(metric_dto.reasons),
            ])
            continue
        for row in metric_dto.rows:
            writer.writerow([
                project_key,
                subject_key,
                pair_id,
                cond_label,
                metric_dto.metric,
                row.get("band", ""),
                row.get("channel", ""),
                _format_num(row.get("a")),
                _format_num(row.get("b")),
                _format_num(row.get("delta")),
                row.get("unit") or metric_dto.unit,
                metric_dto.direction,
                row.get("status") or metric_dto.status,
                row.get("reason") or "; ".join(metric_dto.reasons),
            ])
    csv_content = buf.getvalue()
    csv_sha256 = hashlib.sha256(csv_content.encode("utf-8")).hexdigest()

    sidecar_payload = {
        "schema_version": COMPARISON_RULE_VERSION,
        "comparison_id": comparison_id,
        "pair_id": pair_id,
        "project_key": project_key,
        "subject_key": subject_key,
        "subject_verification": subject_verification,
        "overlap_notice": overlap_notice,
        "direction": "B-A",
        "implementation_version": implementation_version(),
        "side_a": side_a.model_dump(mode="json"),
        "side_b": side_b.model_dump(mode="json"),
        "metrics": [
            {
                "metric": m.metric,
                "status": m.status,
                "reasons": m.reasons,
                "unit": m.unit,
                "direction": m.direction,
                "summary": m.summary,
                "row_count": len(m.rows),
            }
            for m in metrics
        ],
        "csv_sha256": csv_sha256,
    }
    sidecar_json = json.dumps(sidecar_payload, ensure_ascii=False, indent=2, sort_keys=True)
    export_sha256 = hashlib.sha256((csv_content + sidecar_json).encode("utf-8")).hexdigest()
    return csv_content, sidecar_json, export_sha256
