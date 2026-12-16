"""Coordinate application requests using the shared MNE inverse operator cache."""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from threading import Lock
from typing import TypeVar

import numpy as np

from app.scientific.primitives import SourceEstimateResult, SourceLocalizationUnavailableError
from app.scientific.primitives.source_gate_execution_scope import reuse_source_gate_for_batches
from app.scientific.primitives.source_localization_gate import _fast_asset_signature

_INVERSE_APPLICATION_LOCK = Lock()
_Result = TypeVar("_Result")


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

    with reuse_source_gate_for_batches(base, gate, _fast_asset_signature(base)):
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
    """Keep MNE's temporary mutation of its cached inverse private to each solve."""
    # MNE prepare_inverse_operator(copy="non-src") temporarily clears orig["src"].
    # A build lock cannot protect concurrent calls applying the already cached inverse.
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
