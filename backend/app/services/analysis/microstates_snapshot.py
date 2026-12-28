"""Execution snapshot builder for microstates analysis responses."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from app.core.execution_snapshot_builder import build_execution_snapshot
from app.core.execution_snapshot_extractors import extract_signal_processing
from app.scientific.contracts.execution_snapshot import SnapshotParamItem


def build_microstates_execution_snapshot(
    *,
    effective_evidence: Mapping[str, Any],
    preprocessing: Mapping[str, Any] | None,
    bandpass_hz: Sequence[float],
    notch_hz: float | None,
    preprocessing_identity: str,
    n_clusters: int,
    used_gfp_peak_count: int,
    gfp_peak_count: int,
    global_gev: float,
    min_segment_ms: float,
    effective_montage_id: str | None,
    warnings: Sequence[str] = (),
) -> dict[str, Any]:
    """Assemble execution-snapshot-v1 for a microstates analyze response."""
    bp0, bp1 = float(bandpass_hz[0]), float(bandpass_hz[1])
    return build_execution_snapshot(
        effective_evidence=effective_evidence,
        algorithm_label="脑电微状态",
        signal_processing=extract_signal_processing(
            preprocessing=preprocessing,
            filter_low_hz=bp0,
            filter_high_hz=bp1,
            notch_hz=notch_hz,
            filter_phase="zero_phase",
            preprocessing_identity=preprocessing_identity,
        ),
        algorithm_params=[
            SnapshotParamItem("n_clusters", "类别数 K", str(n_clusters)),
            SnapshotParamItem("bandpass", "微状态带通", f"{bp0:g}–{bp1:g} Hz"),
            SnapshotParamItem("gfp_peaks", "GFP 峰值数", f"{used_gfp_peak_count}/{gfp_peak_count}"),
            SnapshotParamItem("global_gev", "全局解释方差 (GEV)", f"{global_gev * 100:.1f}%"),
            SnapshotParamItem("min_segment_ms", "最小时段", f"{float(min_segment_ms):g} ms"),
        ],
        input_unit="µV",
        scope_kind="window",
        selected_montage_id=effective_montage_id,
        warnings=warnings,
    )
