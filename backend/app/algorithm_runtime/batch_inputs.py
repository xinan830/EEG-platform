"""Optional source capabilities. The runtime never opens a recording."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol, TYPE_CHECKING, runtime_checkable

import numpy as np

if TYPE_CHECKING:
    from app.scientific.electrodes.roles import PosteriorRoiPlan


@runtime_checkable
class PosteriorBatchSource(Protocol):
    def resolve_batch_posterior_roi(self, preferred_channel: str | None) -> PosteriorRoiPlan: ...


def supports_strict_batch(source: object, *, posterior: bool = False) -> bool:
    """A source with serial-only ROI support must keep its own serial semantics."""
    if not callable(getattr(source, "iter_batch_strict_spectra", None)):
        return False
    if posterior and hasattr(source, "load_posterior_roi_spectrum"):
        if not isinstance(source, PosteriorBatchSource):
            return False
    return getattr(source, "strict_batch_enabled", True)


@dataclass(frozen=True)
class SpectrogramRead:
    channel: str
    start_sample: int
    end_sample: int
    start_s: float
    end_s: float
    context_s: float
    low_hz: float
    high_hz: float
    output_high_hz: float
    notch_hz: float | None
    check_cancelled: Callable[[], None] | None


@dataclass(frozen=True)
class SpectrogramBlock:
    samples_v: np.ndarray
    start_sample: int
    context_samples: int
    total_samples: int
    sfreq_hz: float
    montage_id: str
    montage_fingerprint: str
    gaps: list[dict[str, Any]]
    filter_evidence: dict[str, Any]
    notch_q: float


@runtime_checkable
class SpectrogramBatchSource(Protocol):
    def supports_spectrogram_batch(self) -> bool: ...

    def read_spectrogram_batch(self, request: SpectrogramRead) -> SpectrogramBlock: ...
