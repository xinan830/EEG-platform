"""Pure scientific Tort Modulation Index PAC engine with segment-preserving surrogates and BH-FDR."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from collections.abc import Callable
from typing import Mapping, Sequence

import numpy as np
from scipy.signal import butter, hilbert, sosfiltfilt

from .pac_statistics import tort_modulation_index, benjamini_hochberg_fdr, surrogate_p_value
from .gap_filter import finite_runs

PAC_ALGORITHM_VERSION = "pac-tort-mi-v2"
PAC_N_PHASE_BINS = 18
DEFAULT_PHASE_FREQS_HZ: tuple[float, ...] = (4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0)
DEFAULT_AMP_FREQS_HZ: tuple[float, ...] = (14.0, 18.0, 22.0, 26.0, 30.0, 35.0, 40.0, 45.0)


@dataclass(frozen=True)
class PacCellResult:
    phase_freq_hz: float
    amp_freq_hz: float
    available: bool
    mi: float | None
    p_value: float | None
    q_value: float | None
    significant: bool
    clean_cycles: float
    unavailable_reason: str | None
    surrogate_status: str
    phase_bin_distribution: tuple[float, ...] | None = None


@dataclass(frozen=True)
class PacChannelResult:
    channel: str
    mi_matrix: list[list[float | None]]
    p_value_matrix: list[list[float | None]]
    q_value_matrix: list[list[float | None]]
    significant_matrix: list[list[bool]]
    unavailable_reason_matrix: list[list[str | None]]
    inference_status_matrix: list[list[str]]
    tested_cell_count: int
    peak_phase_freq_hz: float | None
    peak_amp_freq_hz: float | None
    peak_mi: float | None
    peak_p_value: float | None
    peak_q_value: float | None
    peak_significant: bool
    peak_phase_histogram: list[float] | None
    valid_cell_count: int
    total_cell_count: int


@dataclass(frozen=True)
class PacComodulogramResult:
    algorithm_version: str
    phase_freqs_hz: tuple[float, ...]
    amp_freqs_hz: tuple[float, ...]
    phase_bandwidth_hz: float
    amp_bandwidth_hz: float | None
    n_bins: int
    n_surrogates: int
    random_seed: int
    fdr_alpha: float
    family_size: int
    channels: tuple[PacChannelResult, ...]


def _extract_analytic_segments(
    col_v: np.ndarray,
    runs: Sequence[tuple[int, int]],
    sfreq: float,
    low_hz: float,
    high_hz: float,
    *,
    filter_order: int,
    trim_samples: int,
    min_kept_samples: int,
    mode: str,
    check_cancelled: Callable[[], None],
) -> list[np.ndarray]:
    sos = butter(int(filter_order), [low_hz, high_hz], btype="bandpass", fs=sfreq, output="sos")
    min_filt_len = 3 * (2 * int(filter_order) + 1) + 1
    out: list[np.ndarray] = []
    for s, e in runs:
        check_cancelled()
        seg = col_v[s:e]
        if seg.size < min_filt_len or seg.size <= 2 * trim_samples + min_kept_samples:
            continue
        filtered = sosfiltfilt(sos, seg)
        analytic = hilbert(filtered)
        trimmed = analytic[trim_samples:seg.size - trim_samples]
        if trimmed.size >= min_kept_samples:
            out.append(np.angle(trimmed) if mode == "phase" else np.abs(trimmed))
    return out


def compute_pac_comodulogram(
    values_v: np.ndarray,
    sfreq: float,
    channel_names: Sequence[str],
    *,
    bad_intervals_samples: Sequence[tuple[int, int]] = (),
    channel_bad_intervals_samples: Mapping[str, Sequence[tuple[int, int]]] | None = None,
    phase_freqs_hz: Sequence[float] = DEFAULT_PHASE_FREQS_HZ,
    amp_freqs_hz: Sequence[float] = DEFAULT_AMP_FREQS_HZ,
    phase_bandwidth_hz: float = 2.0,
    amp_bandwidth_hz: float | None = None,
    filter_order: int = 4,
    n_bins: int = PAC_N_PHASE_BINS,
    edge_trim_cycles: float = 2.0,
    min_cycles_per_segment: float = 3.0,
    min_total_cycles: float = 20.0,
    n_surrogates: int = 200,
    random_seed: int = 42,
    fdr_alpha: float = 0.05,
    preprocessing_band_hz: tuple[float, float] | None = None,
    preprocessing_notch_hz: float | None = None,
    preprocessing_notch_q: float = 30.0,
    check_cancelled: Callable[[], None] = lambda: None,
) -> PacComodulogramResult:
    """Compute Tort MI static comodulograms with contiguous-segment filtering, surrogates, and BH-FDR."""
    data = np.asarray(values_v, dtype=np.float64)
    if data.ndim != 2 or data.shape[1] != len(channel_names):
        raise ValueError("PAC_INPUT_SHAPE_MISMATCH")
    n_samples, _ = data.shape
    rate = float(sfreq)
    p_freqs = tuple(float(f) for f in phase_freqs_hz)
    a_freqs = tuple(float(f) for f in amp_freqs_hz)
    positive = (rate, phase_bandwidth_hz, edge_trim_cycles, min_cycles_per_segment, min_total_cycles,
                *(p_freqs + a_freqs), *((amp_bandwidth_hz,) if amp_bandwidth_hz is not None else ()))
    if not p_freqs or not a_freqs or not all(np.isfinite(v) and v > 0 for v in positive):
        raise ValueError("PAC_INVALID_FREQUENCY_OR_CYCLE_PARAMETER")
    if len(set(p_freqs)) != len(p_freqs) or len(set(a_freqs)) != len(a_freqs):
        raise ValueError("PAC_DUPLICATE_FREQUENCY")
    if len({str(n).casefold() for n in channel_names}) != len(channel_names) or not channel_names:
        raise ValueError("PAC_INVALID_CHANNEL_NAMES")
    if (type(n_bins) is not int or n_bins != PAC_N_PHASE_BINS or type(filter_order) is not int
            or not 2 <= filter_order <= 6 or type(n_surrogates) is not int or not 0 <= n_surrogates <= 1000
            or type(random_seed) is not int or random_seed < 0
            or not np.isfinite(fdr_alpha) or not 0 < fdr_alpha < 1):
        raise ValueError("PAC_INVALID_INFERENCE_PARAMETERS")
    if preprocessing_band_hz is not None:
        lo, hi = preprocessing_band_hz
        if not (np.isfinite(lo) and np.isfinite(hi) and 0 < lo < hi < rate / 2):
            raise ValueError("PAC_INVALID_PREPROCESSING_BAND")
    if preprocessing_notch_hz is not None and not (
            np.isfinite(preprocessing_notch_hz) and 0 < preprocessing_notch_hz < rate / 2
            and np.isfinite(preprocessing_notch_q) and preprocessing_notch_q > 0):
        raise ValueError("PAC_INVALID_PREPROCESSING_NOTCH")
    check_cancelled()

    global_bad = np.zeros(n_samples, dtype=bool)
    for start, end in bad_intervals_samples:
        s, e = max(0, int(start)), min(n_samples, int(end))
        if e > s:
            global_bad[s:e] = True
    ch_bad_map = {k.casefold(): v for k, v in (channel_bad_intervals_samples or {}).items()}

    # Store per-channel raw cells so we can apply BH-FDR across the full family of valid p-values
    raw_cells: list[list[list[dict[str, object]]]] = []
    fdr_coords: list[tuple[int, int, int]] = []
    fdr_pvals: list[float] = []

    for ch_idx, ch_name in enumerate(channel_names):
        check_cancelled()
        col = data[:, ch_idx]
        bad_mask = global_bad | (~np.isfinite(col))
        for start, end in ch_bad_map.get(str(ch_name).casefold(), ()):
            s, e = max(0, int(start)), min(n_samples, int(end))
            if e > s:
                bad_mask[s:e] = True

        min_run = 3 * (2 * int(filter_order) + 1) + 1
        runs = [(s, e) for s, e in finite_runs(~bad_mask) if e - s >= min_run]
        ch_grid: list[list[dict[str, object]]] = []

        # Cache filtered/trimmed phase & amp segments per frequency index within channel
        phase_cache: dict[int, tuple[list[np.ndarray], int]] = {}
        amp_cache: dict[tuple[int, int], list[np.ndarray]] = {}

        for ip, fp in enumerate(p_freqs):
            row_cells: list[dict[str, object]] = []
            p_lo, p_hi = fp - phase_bandwidth_hz * 0.5, fp + phase_bandwidth_hz * 0.5
            trim_n = max(1, int(round((edge_trim_cycles / fp) * rate)))
            min_seg_n = max(1, int(round((min_cycles_per_segment / fp) * rate)))

            for ia, fa in enumerate(a_freqs):
                check_cancelled()
                bw_a = float(amp_bandwidth_hz) if amp_bandwidth_hz is not None else max(4.0, 2.0 * fp)
                a_lo, a_hi = fa - bw_a * 0.5, fa + bw_a * 0.5
                cell: dict[str, object] = {
                    "available": False, "mi": None, "p": None, "q": None,
                    "sig": False, "reason": None, "hist": None, "inference": "mi_unavailable",
                }
                if p_lo <= 0.0 or a_lo <= 0.0:
                    cell["reason"] = "INVALID_LOW_FREQUENCY"
                elif a_lo <= p_hi:
                    cell["reason"] = "PHASE_AMP_BAND_OVERLAP"
                elif p_hi >= rate * 0.5 or a_hi >= rate * 0.5:
                    cell["reason"] = "NYQUIST_EXCEEDED"
                elif preprocessing_band_hz is not None and (
                        min(p_lo, a_lo) < preprocessing_band_hz[0] or max(p_hi, a_hi) > preprocessing_band_hz[1]):
                    cell["reason"] = "PREPROCESSING_BAND_UNSUPPORTED"
                elif preprocessing_notch_hz is not None and any(
                        lo <= preprocessing_notch_hz + preprocessing_notch_hz / (2 * preprocessing_notch_q)
                        and hi >= preprocessing_notch_hz - preprocessing_notch_hz / (2 * preprocessing_notch_q)
                        for lo, hi in ((p_lo, p_hi), (a_lo, a_hi))):
                    cell["reason"] = "PREPROCESSING_NOTCH_INTERSECTION"
                elif not runs:
                    cell["reason"] = "INSUFFICIENT_CLEAN_SEGMENTS"
                else:
                    if ip not in phase_cache:
                        ph_segs = _extract_analytic_segments(
                            col, runs, rate, p_lo, p_hi,
                            filter_order=filter_order, trim_samples=trim_n,
                            min_kept_samples=min_seg_n, mode="phase", check_cancelled=check_cancelled,
                        )
                        phase_cache[ip] = (ph_segs, trim_n)
                    ph_segs, _ = phase_cache[ip]
                    if not ph_segs:
                        cell["reason"] = "INSUFFICIENT_SEGMENT_CYCLES"
                    else:
                        total_cycles = sum(seg.size for seg in ph_segs) * fp / rate
                        if total_cycles < min_total_cycles:
                            cell["reason"] = "INSUFFICIENT_TOTAL_CYCLES"
                        else:
                            cache_key = (ip, ia)
                            if cache_key not in amp_cache:
                                amp_cache[cache_key] = _extract_analytic_segments(
                                    col, runs, rate, a_lo, a_hi,
                                    filter_order=filter_order, trim_samples=trim_n,
                                    min_kept_samples=min_seg_n, mode="amp", check_cancelled=check_cancelled,
                                )
                            am_segs = amp_cache[cache_key]
                            if len(am_segs) != len(ph_segs) or not am_segs:
                                cell["reason"] = "INSUFFICIENT_CLEAN_SEGMENTS"
                            else:
                                all_ph = np.concatenate(ph_segs)
                                all_am = np.concatenate(am_segs)
                                mi_val, hist, reason = tort_modulation_index(all_ph, all_am, n_bins=n_bins)
                                if mi_val is None:
                                    cell["reason"] = reason
                                else:
                                    cell["available"] = True
                                    cell["mi"] = mi_val
                                    cell["hist"] = list(hist) if hist is not None else None
                                    min_shift = max(1, int(round(max(1.0 / fp, 0.5) * rate)))
                                    # Each cell owns its RNG; channel subset/order cannot change its empirical p.
                                    identity = json.dumps([random_seed, str(ch_name).casefold(), fp, fa])
                                    seed = int.from_bytes(hashlib.sha256(identity.encode()).digest()[:16], "little")
                                    p_val, status = surrogate_p_value(
                                        ph_segs, am_segs, mi_val,
                                        n_bins=n_bins, n_surrogates=n_surrogates,
                                        min_shift_samples=min_shift, rng=np.random.default_rng(seed),
                                        check_cancelled=check_cancelled,
                                    )
                                    cell["p"] = p_val
                                    cell["inference"] = status
                                    if p_val is not None:
                                        fdr_coords.append((ch_idx, ip, ia))
                                        fdr_pvals.append(p_val)
                row_cells.append(cell)
            ch_grid.append(row_cells)
        raw_cells.append(ch_grid)

    q_vals = benjamini_hochberg_fdr(fdr_pvals)
    for (ci, ip, ia), qv in zip(fdr_coords, q_vals):
        cell = raw_cells[ci][ip][ia]
        cell["q"] = qv
        cell["sig"] = bool(qv < float(fdr_alpha))

    channel_results: list[PacChannelResult] = []
    total_cells = len(p_freqs) * len(a_freqs)
    for ch_idx, ch_name in enumerate(channel_names):
        grid = raw_cells[ch_idx]
        mi_mat = [[c["mi"] for c in row] for row in grid]
        p_mat = [[c["p"] for c in row] for row in grid]
        q_mat = [[c["q"] for c in row] for row in grid]
        s_mat = [[bool(c["sig"]) for c in row] for row in grid]
        r_mat = [[c["reason"] for c in row] for row in grid]

        best_cell: dict[str, object] | None = None
        best_fp = best_fa = None
        valid_count = 0
        for ip, fp in enumerate(p_freqs):
            for ia, fa in enumerate(a_freqs):
                c = grid[ip][ia]
                if c["available"]:
                    valid_count += 1
                    if best_cell is None or float(c["mi"]) > float(best_cell["mi"]):  # type: ignore[arg-type]
                        best_cell, best_fp, best_fa = c, fp, fa

        channel_results.append(
            PacChannelResult(
                channel=str(ch_name),
                mi_matrix=mi_mat,  # type: ignore[arg-type]
                p_value_matrix=p_mat,  # type: ignore[arg-type]
                q_value_matrix=q_mat,  # type: ignore[arg-type]
                significant_matrix=s_mat,
                unavailable_reason_matrix=r_mat,  # type: ignore[arg-type]
                inference_status_matrix=[[str(c["inference"]) for c in row] for row in grid],
                tested_cell_count=sum(c["p"] is not None for row in grid for c in row),
                peak_phase_freq_hz=best_fp,
                peak_amp_freq_hz=best_fa,
                peak_mi=best_cell["mi"] if best_cell else None,  # type: ignore[arg-type]
                peak_p_value=best_cell["p"] if best_cell else None,  # type: ignore[arg-type]
                peak_q_value=best_cell["q"] if best_cell else None,  # type: ignore[arg-type]
                peak_significant=bool(best_cell["sig"]) if best_cell else False,
                peak_phase_histogram=best_cell["hist"] if best_cell else None,  # type: ignore[arg-type]
                valid_cell_count=valid_count,
                total_cell_count=total_cells,
            )
        )

    return PacComodulogramResult(
        algorithm_version=PAC_ALGORITHM_VERSION,
        phase_freqs_hz=p_freqs,
        amp_freqs_hz=a_freqs,
        phase_bandwidth_hz=float(phase_bandwidth_hz),
        amp_bandwidth_hz=None if amp_bandwidth_hz is None else float(amp_bandwidth_hz),
        n_bins=int(n_bins),
        n_surrogates=int(n_surrogates),
        random_seed=int(random_seed),
        fdr_alpha=float(fdr_alpha),
        family_size=len(fdr_pvals),
        channels=tuple(channel_results),
    )
