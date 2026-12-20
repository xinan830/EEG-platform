"""Coordinate application requests using the shared MNE inverse operator cache."""

from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import TypeVar

import numpy as np

from app.scientific.primitives import SourceEstimateResult, SourceLocalizationUnavailableError
from app.scientific.primitives import reuse_source_gate_for_batches
from app.scientific.primitives import source_asset_signature
from .source_localization_sampling import SampledSourceWindow

_INVERSE_APPLICATION_LOCK = Lock()
_Result = TypeVar("_Result")
_SUMMARY_BATCH_SAMPLES = 128  # ~60 MiB for the three-component ico-5 float64 matrix.


@dataclass(frozen=True)
class SourceWindowSummary:
    """Full-window cortical summary statistics accumulated in a single pass."""

    mean_scores: np.ndarray
    rms_scores: np.ndarray
    sample_count: int


def run_with_source_gate(
    gate: Mapping[str, object],
    run: Callable[[Callable[[], None]], _Result],
    inspect: Callable[..., dict[str, object]],
    asset_dir: Path | str | None,
) -> _Result:
    """Reuse checked evidence while computing, then revalidate before publication."""
    base = Path(str(gate["asset_dir"])).resolve()

    def verify_before_publish() -> None:
        final = inspect(asset_dir, allow_scoped_reuse=False)
        if not final["available"] or final.get("manifest_sha256") != gate.get("manifest_sha256"):
            raise SourceLocalizationUnavailableError(
                "SOURCE_MODEL_ASSETS_CHANGED_DURING_VALIDATION",
                "源定位资产在本次计算期间发生变化，请重新估计。",
            )

    with reuse_source_gate_for_batches(base, gate, source_asset_signature(base)):
        return run(verify_before_publish)


def execute_source_solve(
    solve: Callable[..., SourceEstimateResult],
    data_v: np.ndarray,
    sfreq_hz: float,
    channel_names: Sequence[str],
    *,
    asset_dir: Path | str | None,
    snr: float,
    check_cancelled: Callable[[], None],
) -> SourceEstimateResult:
    """Serialize MNE applications and bound concurrent working memory across requests."""
    while not _INVERSE_APPLICATION_LOCK.acquire(timeout=0.05):
        check_cancelled()
    try:
        check_cancelled()
        return solve(
            data_v, sfreq_hz, channel_names,
            asset_dir=asset_dir, snr=snr, check_cancelled=check_cancelled,
        )
    finally:
        _INVERSE_APPLICATION_LOCK.release()


def solve_source_window(
    solve: Callable[..., SourceEstimateResult],
    window: SampledSourceWindow,
    sfreq_hz: float,
    channel_names: Sequence[str],
    *,
    asset_dir: Path | str | None,
    snr: float,
    check_cancelled: Callable[[], None],
    chunk_lease: Callable[[], AbstractContextManager] = nullcontext,
) -> tuple[SourceEstimateResult, SourceWindowSummary]:
    """Keep display precision independent of batching and compute mean & RMS over all clean samples."""
    if not window.clean_runs:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA",
            "没有可用于汇总的有效样本。",
        )

    def apply(samples: np.ndarray) -> SourceEstimateResult:
        with chunk_lease():
            return execute_source_solve(
                solve, samples, sfreq_hz, channel_names, asset_dir=asset_dir,
                snr=snr, check_cancelled=check_cancelled,
            )

    total: np.ndarray | None = None
    total_sq: np.ndarray | None = None
    first_chunk_res: SourceEstimateResult | None = None
    count = 0
    for run in window.clean_runs:
        for offset in range(0, len(run), _SUMMARY_BATCH_SAMPLES):
            check_cancelled()
            chunk = run[offset:offset + _SUMMARY_BATCH_SAMPLES]
            chunk_res = apply(chunk)
            if first_chunk_res is None:
                first_chunk_res = chunk_res
                n_verts = chunk_res.scores.shape[0]
                total = np.zeros(n_verts, dtype=np.float64)
                total_sq = np.zeros(n_verts, dtype=np.float64)
            assert total is not None and total_sq is not None
            total += np.sum(chunk_res.scores, axis=1, dtype=np.float64)
            total_sq += np.sum(np.square(chunk_res.scores, dtype=np.float64), axis=1, dtype=np.float64)
            count += len(chunk)
    check_cancelled()
    if not count or first_chunk_res is None or total is None or total_sq is None:
        raise SourceLocalizationUnavailableError(
            "SOURCE_LOCALIZATION_INSUFFICIENT_CLEAN_DATA", "没有可用于汇总的有效样本。"
        )
    if window.frame_vectors:
        frames = apply(np.stack(window.frame_vectors))
    else:
        n_verts = first_chunk_res.scores.shape[0]
        frames = SourceEstimateResult(
            scores=np.empty((n_verts, 0), dtype=np.float64),
            canonical_channels=first_chunk_res.canonical_channels,
            lh_vertex_count=first_chunk_res.lh_vertex_count,
            rh_vertex_count=first_chunk_res.rh_vertex_count,
            peak_vertex_global=0,
            peak_hemi="lh",
            peak_vertex_hemi=0,
            peak_position_mm=(0.0, 0.0, 0.0),
            frame_peak_positions_mm=(),
            coordinate_frame=first_chunk_res.coordinate_frame,
            vertex_mapping_id=first_chunk_res.vertex_mapping_id,
            display_surface_sha256=first_chunk_res.display_surface_sha256,
            peak_value=0.0,
            spatial_dispersion_mm=0.0,
            method=first_chunk_res.method,
            snr=first_chunk_res.snr,
            loose=first_chunk_res.loose,
            depth=first_chunk_res.depth,
            noise_cov_source=first_chunk_res.noise_cov_source,
            manifest_sha256=first_chunk_res.manifest_sha256,
        )
    return frames, SourceWindowSummary(
        mean_scores=total / count,
        rms_scores=np.sqrt(total_sq / count),
        sample_count=count,
    )
