"""Pure NumPy/SciPy EEG functional connectivity primitives (wPLI, Coherence, PLV).

Input signals must be float64 arrays of shape (samples, channels) in Volts (V).
Output connectivity matrices are symmetric in [0.0, 1.0] with zero diagonal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ

CONNECTIVITY_ALGORITHM_VERSION = "functional-connectivity-v5"

METRIC_LABELS: dict[str, str] = {
    "wpli": "去偏平方 wPLI",
    "coherence": "Magnitude-squared coherence（平方相干）",
    "plv": "PLV（锁相值）",
}

BAND_LABELS: dict[str, str] = {
    "delta": "Delta (1–4 Hz)",
    "theta": "Theta (4–8 Hz)",
    "alpha": "Alpha (8–13 Hz)",
    "beta": "Beta (13–30 Hz)",
    "gamma": "Gamma (30–50 Hz)",
}

BAND_RANGES_HZ: dict[str, tuple[float, float]] = {
    name: (float(low), float(high)) for name, low, high in FREQUENCY_BANDS_HZ
}

NON_CORTICAL_CHANNEL_KEYS = frozenset({"A1", "A2", "M1", "M2", "TP9", "TP10", "REF", "GND"})
_REF_SUFFIXES = ("-REF", "-AVG", "-A1", "-A2", "-M1", "-M2")


class ConnectivityUnavailableError(ValueError):
    """Raised when a window cannot produce a valid functional connectivity estimate."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def canonical_channel_key(name: str) -> str:
    """Normalize an EEG channel label to its canonical site key for reference filtering."""
    key = (name or "").strip().upper()
    if key.startswith("EEG "):
        key = key[4:].strip()
    for suffix in _REF_SUFFIXES:
        if key.endswith(suffix):
            key = key[: -len(suffix)].strip()
            break
    return key


def frequency_band_mask(frequencies_hz: np.ndarray, band: str) -> np.ndarray:
    """Select FFT bins in the half-open frequency interval [low, high)."""
    low_hz, high_hz = BAND_RANGES_HZ[band]
    return (frequencies_hz >= low_hz) & (frequencies_hz < high_hz)


@dataclass(frozen=True)
class ConnectivityResult:
    metric: str
    metric_label: str
    band: str
    band_label: str
    band_range_hz: tuple[float, float]
    channels: tuple[str, ...]
    excluded_unusable_channels: tuple[str, ...]
    matrix: np.ndarray
    edges: list[dict[str, object]]
    hubs: list[dict[str, object]]
    mean_strength: float
    max_strength: float
    epoch_count: int
    clean_epoch_count: int
    epoch_s: float
    unclipped_wpli_matrix: list[list[float]] | None = None


MIN_CLEAN_EPOCHS = 5
MIN_CHANNEL_SPAN_V = 1e-12


def compute_functional_connectivity(
    data_v: np.ndarray,
    sfreq_hz: float,
    channel_names: Sequence[str],
    *,
    metric: str = "wpli",
    band: str = "alpha",
    artifact_peak_uv: float | None = None,
) -> ConnectivityResult:
    """Compute undirected EEG functional connectivity matrix for a preprocessed window (Volts)."""
    if metric not in METRIC_LABELS:
        raise ValueError(f"不支持的功能连接指标: {metric}")
    if band not in BAND_RANGES_HZ:
        raise ValueError(f"不支持的频段: {band}")
    if not np.isfinite(sfreq_hz) or sfreq_hz <= 0:
        raise ValueError("采样率必须为正数")

    values = np.asarray(data_v, dtype=np.float64)
    if values.ndim != 2 or values.shape[1] < 2 or len(channel_names) != values.shape[1]:
        raise ConnectivityUnavailableError(
            "INSUFFICIENT_CORTICAL_CHANNELS",
            "功能连接计算至少需要 2 个有效皮层通道。",
        )

    low_hz, high_hz = BAND_RANGES_HZ[band]
    if high_hz >= float(sfreq_hz) * 0.5:
        raise ConnectivityUnavailableError(
            "BAND_EXCEEDS_NYQUIST",
            f"目标频段上限 {high_hz:g} Hz 超出奈奎斯特频率 {sfreq_hz * 0.5:g} Hz。",
        )

    # Keep five cycles of the lowest frequency and avoid counting overlapping samples as new observations.
    ep_n = int(np.ceil(max(2.0, 5.0 / low_hz) * sfreq_hz))
    total_epochs = values.shape[0] // ep_n
    if total_epochs < MIN_CLEAN_EPOCHS:
        raise ConnectivityUnavailableError(
            "INSUFFICIENT_WINDOW_DURATION",
            f"{BAND_LABELS[band]} 至少需要 {MIN_CLEAN_EPOCHS * ep_n / sfreq_hz:g} 秒，"
            f"以取得 {MIN_CLEAN_EPOCHS} 个互不重叠分段。",
        )
    values = values[:total_epochs * ep_n]
    finite = np.isfinite(values)
    span = np.max(values, axis=0, where=finite, initial=-np.inf) - np.min(
        values, axis=0, where=finite, initial=np.inf
    )
    usable = span > MIN_CHANNEL_SPAN_V
    excluded = tuple(name for name, keep in zip(channel_names, usable, strict=True) if not keep)
    names = tuple(name for name, keep in zip(channel_names, usable, strict=True) if keep)
    if len(names) < 2:
        raise ConnectivityUnavailableError(
            "INSUFFICIENT_USABLE_CHANNELS",
            "剔除平直或无有限样本的通道后，功能连接至少需要 2 个有效通道。",
        )
    epochs = values[:, usable].reshape(total_epochs, ep_n, len(names))

    # Demean per epoch & channel, then reject non-finite epochs. Amplitude rejection
    # is opt-in and is normally supplied by the preprocessing artifact policy.
    finite_mask = np.isfinite(epochs).all(axis=(1, 2))
    epochs = epochs - np.where(finite_mask[:, None, None], np.mean(epochs, axis=1, keepdims=True), 0.0)
    if artifact_peak_uv is not None and artifact_peak_uv > 0:
        peak_limit_v = float(artifact_peak_uv) * 1e-6
        amp_mask = np.max(np.abs(epochs), axis=(1, 2)) <= peak_limit_v
        clean_mask = finite_mask & amp_mask
    else:
        clean_mask = finite_mask

    clean_epochs = epochs[clean_mask]
    clean_count = int(clean_epochs.shape[0])
    if clean_count < MIN_CLEAN_EPOCHS:
        raise ConnectivityUnavailableError(
            "INSUFFICIENT_CLEAN_EPOCHS",
            f"有效干净分段不足（{clean_count}/{total_epochs}），至少需要 {MIN_CLEAN_EPOCHS} 个干净分段。",
        )

    freqs = np.fft.rfftfreq(ep_n, d=1.0 / float(sfreq_hz))
    band_mask = frequency_band_mask(freqs, band)
    if not np.any(band_mask):
        raise ConnectivityUnavailableError(
            "BAND_BINS_UNAVAILABLE",
            f"当前分段长度下 {BAND_LABELS[band]} 没有可用频率采样点。",
        )

    hann = np.hanning(ep_n).astype(np.float64)[None, :, None]
    spectra = np.fft.rfft(clean_epochs * hann, axis=1)[:, band_mask, :]
    n_bins = int(spectra.shape[1])
    n_ch = len(names)

    if metric == "wpli":
        im_sum = np.zeros((n_bins, n_ch, n_ch), dtype=np.float64)
        im_abs_sum = np.zeros((n_bins, n_ch, n_ch), dtype=np.float64)
        im_squared_sum = np.zeros_like(im_sum)
        csd_abs_sum = np.zeros((n_bins, n_ch, n_ch), dtype=np.float64)
        for k in range(clean_count):
            xk = spectra[k]
            csd_k = np.einsum("fi,fj->fij", xk, xk.conj())
            im_s = np.imag(csd_k)
            im_sum += im_s
            im_abs_sum += np.abs(im_s)
            im_squared_sum += im_s ** 2
            csd_abs_sum += np.abs(csd_k)
        # Vinck et al. (2011): subtract self-products before forming the squared wPLI.
        denom = im_abs_sum ** 2 - im_squared_sum
        valid_im = denom > (1e-10 * csd_abs_sum) ** 2
        conn_f = np.divide(im_sum ** 2 - im_squared_sum, denom, out=np.zeros_like(im_sum), where=valid_im)
    elif metric == "coherence":
        csd_sum = np.zeros((n_bins, n_ch, n_ch), dtype=np.complex128)
        psd_sum = np.zeros((n_bins, n_ch), dtype=np.float64)
        for k in range(clean_count):
            xk = spectra[k]
            csd_sum += np.einsum("fi,fj->fij", xk, xk.conj())
            psd_sum += np.real(xk * xk.conj())
        denom = np.einsum("fi,fj->fij", psd_sum, psd_sum)
        conn_f = np.divide(
            np.abs(csd_sum) ** 2,
            denom,
            out=np.zeros(csd_sum.shape, dtype=np.float64),
            where=denom > 1e-60,
        )
    else:  # plv
        plv_sum = np.zeros((n_bins, n_ch, n_ch), dtype=np.complex128)
        for k in range(clean_count):
            xk = spectra[k]
            mag = np.maximum(np.abs(xk), 1e-30)
            uk = xk / mag
            plv_sum += np.einsum("fi,fj->fij", uk, uk.conj())
        conn_f = np.abs(plv_sum) / float(clean_count)

    matrix = np.mean(conn_f, axis=0)
    matrix = 0.5 * (matrix + matrix.T)
    # Keep negative estimates through frequency averaging. The display contract is nonnegative.
    np.fill_diagonal(matrix, 0.0)
    raw_wpli = matrix.tolist() if metric == "wpli" else None
    np.clip(matrix, 0.0, 1.0, out=matrix)

    edges: list[dict[str, object]] = []
    for i in range(n_ch):
        for j in range(i + 1, n_ch):
            edges.append({"source": names[i], "target": names[j], "weight": float(matrix[i, j])})
    edges.sort(key=lambda item: float(item["weight"]), reverse=True)

    hubs: list[dict[str, object]] = []
    for i, ch in enumerate(names):
        row = matrix[i]
        deg = float(np.sum(row))
        best_j = int(np.argmax(row)) if deg > 0.0 else None
        hubs.append({
            "channel": ch,
            "weighted_degree": deg,
            "mean_strength": deg / float(max(1, n_ch - 1)),
            "strongest_partner": names[best_j] if best_j is not None else None,
            "strongest_weight": float(row[best_j]) if best_j is not None else None,
        })
    hubs.sort(key=lambda item: float(item["mean_strength"]), reverse=True)

    upper = matrix[np.triu_indices(n_ch, k=1)]
    return ConnectivityResult(
        metric=metric,
        metric_label=METRIC_LABELS[metric],
        band=band,
        band_label=BAND_LABELS[band],
        band_range_hz=(low_hz, high_hz),
        channels=names,
        excluded_unusable_channels=excluded,
        matrix=matrix,
        edges=edges,
        hubs=hubs,
        mean_strength=float(np.mean(upper)) if upper.size else 0.0,
        max_strength=float(np.max(upper)) if upper.size else 0.0,
        epoch_count=total_epochs,
        clean_epoch_count=clean_count,
        epoch_s=ep_n / sfreq_hz,
        unclipped_wpli_matrix=raw_wpli,
    )
