"""Native MRI peak reporting, isolated from template mesh serialization and caching."""

from collections.abc import Callable
from threading import Lock

import mne
import numpy as np

from app.core.config import STORAGE_DIR
from app.models.individual_source import IndividualPeak, IndividualSourceRequest, IndividualSourceResponse
from app.scientific.primitives import (
    SourceLocalizationUnavailableError,
    build_individual_operator,
    individual_model_directory,
    verify_individual_bundle,
)
from .source_localization_sampling import SampledSourceWindow

_model_lock = Lock()


def solve_individual(
    payload: IndividualSourceRequest, recording_id: str, request_id: str | None,
    window: SampledSourceWindow, sfreq: float, channels: list[str], preprocessing_id: str,
    montage_sha: str | None, check: Callable[[], None],
) -> IndividualSourceResponse:
    """Use the validated clean intervals and report scanner RAS peaks without painting fsaverage."""
    if payload.preprocessing_identity != preprocessing_id or payload.montage_snapshot_sha256 != montage_sha:
        raise SourceLocalizationUnavailableError("INDIVIDUAL_INPUT_CHANGED", "预处理或导联已变化，请刷新分析。")
    root = STORAGE_DIR / "individual-source"
    base = individual_model_directory(root, payload.mri_sha256, recording_id)
    while not _model_lock.acquire(timeout=0.05):
        check()
    try:
        check()
        op = build_individual_operator(base, recording_id, payload.mri_sha256, channels, sfreq, check)

        def peak(scores: np.ndarray, time_s: float | None = None) -> IndividualPeak | None:
            index = int(np.argmax(scores))
            if scores[index] <= 0:
                return None
            return IndividualPeak(
                position_mm=tuple(op.positions_mm[index]), hemi="lh" if index < op.left_count else "rh",
                vertex=int(op.vertices[index]), value=float(scores[index]), time_s=time_s,
            )

        sums = np.zeros(len(op.vertices))
        squares = np.zeros_like(sums)
        count = 0
        for run in window.clean_runs:
            for offset in range(0, len(run), 128):
                check()
                scores = op.score(run[offset:offset+128])
                sums += scores.sum(axis=1)
                squares += np.square(scores).sum(axis=1)
                count += scores.shape[1]
        rms = peak(np.sqrt(squares/count))
        mean = peak(sums/count)
        if rms is None or mean is None:
            raise SourceLocalizationUnavailableError("INDIVIDUAL_NO_SIGNAL", "无有效个体源信号。")
        check()
        frames = op.score(np.stack(window.frame_vectors)) if window.frame_vectors else None
        if verify_individual_bundle(base, recording_id, payload.mri_sha256, check) != op.manifest_sha:
            raise SourceLocalizationUnavailableError("INDIVIDUAL_INPUT_CHANGED", "个体资产已变化，请重算。")
        return IndividualSourceResponse(
            request_id=request_id, recording_id=recording_id, mri_sha256=payload.mri_sha256,
            manifest_sha256=op.manifest_sha, mne_version=mne.__version__, channels=channels,
            preprocessing_identity=preprocessing_id, montage_snapshot_sha256=montage_sha,
            sfreq_hz=sfreq, sample_count=count, analysis=payload.analysis, rms=rms, mean=mean,
            frames=[peak(frames[:, s.valid_row_index], s.actual_time_s)
                    if frames is not None and s.available and s.valid_row_index is not None else None
                    for s in window.slots],
        )
    finally:
        _model_lock.release()
