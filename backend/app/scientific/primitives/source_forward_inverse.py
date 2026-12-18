"""Standard-template MNE forward operator and sLORETA inverse solver."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import json
import hashlib
import math
from pathlib import Path
import threading
from typing import Callable, Sequence

import mne
import numpy as np

from .source_geometry import DISPLAY_VERTEX_MAPPING_ID, STANDARD_19_EEG_CHANNELS
from .source_localization_gate import inspect_offline_source_model_assets
from .source_model_approval import APPROVED_DISPLAY_SURFACE_SHA256

SOURCE_LOCALIZATION_ALGORITHM_VERSION = "source-localization-v2-full-window-summary"
SOURCE_LOCALIZATION_METHOD = "sLORETA"
SOURCE_LOCALIZATION_UNIT = "sLORETA (dimensionless standardized score)"
SOURCE_MODEL_ID = "fsaverage-ico5-bem3-sloreta-v1"
MIN_CORTICAL_CHANNELS = 19
DEFAULT_LOOSE = 0.2
DEFAULT_DEPTH = 0.8
DEFAULT_SNR = 3.0
MAX_FORWARD_CACHE = 4
MAX_INVERSE_CACHE = 8

_CHANNEL_ALIASES: dict[str, str] = {
    "T7": "T3",
    "T8": "T4",
    "P7": "T5",
    "P8": "T6",
}
_STANDARD_BY_UPPER: dict[str, str] = {ch.upper(): ch for ch in STANDARD_19_EEG_CHANNELS}
_CACHE_LOCK = threading.Lock()
_KEY_LOCKS = tuple(threading.Lock() for _ in range(32))
_FORWARD_CACHE: OrderedDict[tuple[str, tuple[str, ...], float], dict[str, object]] = OrderedDict()
_INVERSE_CACHE: OrderedDict[tuple[object, ...], object] = OrderedDict()


def _get_key_lock(key: object) -> threading.Lock:
    return _KEY_LOCKS[hash(key) % len(_KEY_LOCKS)]


def clear_source_operator_caches() -> None:
    """Clear bounded forward/inverse operator LRU caches."""
    with _CACHE_LOCK:
        _FORWARD_CACHE.clear()
        _INVERSE_CACHE.clear()


class SourceLocalizationUnavailableError(RuntimeError):
    """Raised when approved offline source assets or scientific evidence are absent."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class SourceEstimateResult:
    """Structured cortical sLORETA output for a segment of EEG data."""

    scores: np.ndarray  # shape (n_vertices, n_times), float64
    canonical_channels: tuple[str, ...]
    lh_vertex_count: int
    rh_vertex_count: int
    peak_vertex_global: int
    peak_hemi: str
    peak_vertex_hemi: int
    peak_position_mm: tuple[float, float, float]
    frame_peak_positions_mm: tuple[tuple[float, float, float], ...]
    coordinate_frame: str
    vertex_mapping_id: str
    display_surface_sha256: str
    peak_value: float
    spatial_dispersion_mm: float
    method: str
    snr: float
    loose: float
    depth: float
    noise_cov_source: str
    manifest_sha256: str


def canonicalize_template_sensor_name(label: str) -> str | None:
    """Map recording channel label to a standard 19-ch template sensor name or None."""
    raw = (label or "").strip()
    if not raw:
        return None
    upper = raw.upper()
    for suffix in ("-REF", "-AVG", "_REF", "_AVG"):
        if upper.endswith(suffix):
            upper = upper[: -len(suffix)].strip()
            break
    upper = _CHANNEL_ALIASES.get(upper, upper)
    return _STANDARD_BY_UPPER.get(upper)


def resolve_template_channels(channel_names: Sequence[str]) -> tuple[list[int], list[str], list[str]]:
    """Return (kept_indices, canonical_names, excluded_names) preserving input order."""
    kept_indices: list[int] = []
    canonical_names: list[str] = []
    excluded_names: list[str] = []
    seen: set[str] = set()
    for idx, name in enumerate(channel_names):
        mapped = canonicalize_template_sensor_name(name)
        if mapped is None or mapped in seen:
            excluded_names.append(name)
            continue
        seen.add(mapped)
        kept_indices.append(idx)
        canonical_names.append(mapped)
    return kept_indices, canonical_names, excluded_names


def build_average_reference_projector(n_channels: int) -> np.ndarray:
    """Construct the common average-reference projection matrix I - (1/N) 1 1^T."""
    if n_channels < 2:
        raise ValueError("Average-reference projection requires at least 2 channels.")
    return np.eye(n_channels, dtype=np.float64) - (1.0 / float(n_channels))


def _default_asset_dir() -> Path:
    return (Path(__file__).resolve().parents[2] / "assets" / "source_model").resolve()


def source_model_manifest_sha256(asset_dir: Path | str | None = None) -> str:
    """Return the digest of the actual offline model manifest bytes."""
    base = Path(asset_dir) if asset_dir is not None else _default_asset_dir()
    return hashlib.sha256((base / "manifest.json").read_bytes()).hexdigest()


def _manifest_digest(base: Path) -> str:
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        return "no-manifest"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    digests = data.get("sha256", {})
    return "|".join(str(digests.get(k, "")) for k in ("fsaverage-bem-sol.fif", "fsaverage-src.fif", "fsaverage-trans.fif"))


def build_template_forward_operator(
    channel_names: Sequence[str],
    asset_dir: Path | str | None = None,
    *,
    sfreq_hz: float = 250.0,
    check_cancelled: Callable[[], None] = lambda: None,
) -> dict[str, object]:
    base = Path(asset_dir).resolve() if asset_dir is not None else _default_asset_dir()
    check_cancelled()
    _require_approved_assets(base)
    return _build_template_forward_operator_unchecked(
        channel_names, base, sfreq_hz=sfreq_hz, check_cancelled=check_cancelled
    )


def _build_template_forward_operator_unchecked(
    channel_names: Sequence[str],
    asset_dir: Path | str,
    *,
    sfreq_hz: float = 250.0,
    check_cancelled: Callable[[], None] = lambda: None,
) -> dict[str, object]:
    """Build a forward operator with bounded LRU caching and per-key build lock."""
    base = Path(asset_dir).resolve()
    if not np.isfinite(sfreq_hz) or sfreq_hz <= 0.0:
        raise ValueError("Sampling frequency must be a finite positive value in Hz.")
    _, canonical, excluded = resolve_template_channels(channel_names)
    if excluded:
        raise ValueError(f"Unsupported or duplicate channels in forward request: {excluded}")
    if len(canonical) < MIN_CORTICAL_CHANNELS:
        raise ValueError(f"At least {MIN_CORTICAL_CHANNELS} template EEG channels required, got {len(canonical)}.")
    # MNE's projector and SVD must always see the same sensor basis.
    canonical = [name for name in STANDARD_19_EEG_CHANNELS if name in canonical]

    manifest_sha = _manifest_digest(base)
    cache_key = (f"{base}:{manifest_sha}", tuple(canonical), float(sfreq_hz))
    with _CACHE_LOCK:
        cached = _FORWARD_CACHE.get(cache_key)
        if cached is not None:
            _FORWARD_CACHE.move_to_end(cache_key)
            return cached

    with _get_key_lock(("fwd", cache_key)):
        with _CACHE_LOCK:
            cached = _FORWARD_CACHE.get(cache_key)
            if cached is not None:
                _FORWARD_CACHE.move_to_end(cache_key)
                return cached

        check_cancelled()
        src = mne.read_source_spaces(str(base / "fsaverage-src.fif"), verbose="ERROR")
        bem = mne.read_bem_solution(str(base / "fsaverage-bem-sol.fif"), verbose="ERROR")
        trans = mne.read_trans(str(base / "fsaverage-trans.fif"), verbose="ERROR")
        check_cancelled()

        info = mne.create_info(list(canonical), float(sfreq_hz), "eeg")
        info.set_montage("colin27_1020")
        fwd = mne.make_forward_solution(
            info, trans=trans, src=src, bem=bem, eeg=True, meg=False, mindist=5.0, n_jobs=1, verbose="ERROR"
        )
        check_cancelled()
        fwd_surf = mne.convert_forward_solution(
            fwd, surf_ori=True, force_fixed=False, use_cps=True, copy=True, verbose="ERROR"
        )
        dummy = mne.EvokedArray(np.zeros((len(canonical), 2), dtype=np.float64), info, verbose="ERROR")
        dummy.set_eeg_reference("average", projection=True, verbose="ERROR")
        info_proj = dummy.info

        src_rr_mri = np.vstack([src[0]["rr"][src[0]["vertno"]], src[1]["rr"][src[1]["vertno"]]]).astype(np.float64)
        bundle: dict[str, object] = {
            "fwd_surf": fwd_surf,
            "info_proj": info_proj,
            "gain_surf": np.asarray(fwd_surf["sol"]["data"], dtype=np.float64),
            "src_rr_head": np.asarray(fwd_surf["source_rr"], dtype=np.float64),
            "src_rr_mri": src_rr_mri,
            "lh_nuse": int(src[0]["nuse"]),
            "rh_nuse": int(src[1]["nuse"]),
            "canonical_channels": tuple(canonical),
            "sfreq_hz": float(sfreq_hz),
            "template_montage_id": "colin27_1020",
            "manifest_sha256": manifest_sha,
        }
        with _CACHE_LOCK:
            _FORWARD_CACHE[cache_key] = bundle
            _FORWARD_CACHE.move_to_end(cache_key)
            while len(_FORWARD_CACHE) > MAX_FORWARD_CACHE:
                _FORWARD_CACHE.popitem(last=False)
        return bundle


def solve_template_sloreta(
    data_v: np.ndarray, sfreq_hz: float, channel_names: Sequence[str], *,
    asset_dir: Path | str | None = None, loose: float = DEFAULT_LOOSE, depth: float = DEFAULT_DEPTH,
    snr: float = DEFAULT_SNR, noise_cov: np.ndarray | None = None, noise_cov_source: str = "ad_hoc_diagonal",
    method: str = SOURCE_LOCALIZATION_METHOD, check_cancelled: Callable[[], None] = lambda: None,
) -> SourceEstimateResult:
    """Solve the approved standard-template sLORETA method on EEG in Volts."""
    if method != SOURCE_LOCALIZATION_METHOD:
        raise ValueError(f"Production source localization is frozen to {SOURCE_LOCALIZATION_METHOD}.")
    if not math.isclose(float(snr), DEFAULT_SNR, rel_tol=0.0, abs_tol=1e-9):
        raise ValueError(f"Production source localization is frozen to snr={DEFAULT_SNR:.1f}.")
    if loose != DEFAULT_LOOSE or depth != DEFAULT_DEPTH or noise_cov is not None or noise_cov_source != "ad_hoc_diagonal":
        raise ValueError("Production source localization requires the approved orientation, depth and noise covariance.")
    bundle = build_template_forward_operator(
        channel_names, asset_dir=asset_dir, sfreq_hz=sfreq_hz, check_cancelled=check_cancelled
    )
    return _solve_template_sloreta_unchecked(
        data_v, sfreq_hz, channel_names, asset_dir=asset_dir, loose=loose, depth=depth, snr=snr,
        noise_cov=noise_cov, noise_cov_source=noise_cov_source, method=method, fwd_bundle=bundle,
        check_cancelled=check_cancelled,
    )


def _solve_template_sloreta_unchecked(
    data_v: np.ndarray,
    sfreq_hz: float,
    channel_names: Sequence[str],
    *,
    asset_dir: Path | str | None = None,
    loose: float = DEFAULT_LOOSE,
    depth: float = DEFAULT_DEPTH,
    snr: float = DEFAULT_SNR,
    noise_cov: np.ndarray | None = None,
    noise_cov_source: str = "ad_hoc_diagonal",
    method: str = SOURCE_LOCALIZATION_METHOD,
    fwd_bundle: dict[str, object] | None = None,
    check_cancelled: Callable[[], None] = lambda: None,
) -> SourceEstimateResult:
    """Unchecked implementation used exclusively by the offline validation script."""
    if not np.isfinite(sfreq_hz) or sfreq_hz <= 0.0:
        raise ValueError("Sampling frequency must be a finite positive value in Hz.")
    if not np.isfinite(snr) or snr <= 0.0:
        raise ValueError("SNR must be a finite positive value.")
    if not np.isfinite(loose) or not 0.0 <= loose <= 1.0:
        raise ValueError("Loose orientation constraint must be between 0 and 1.")
    if not np.isfinite(depth) or depth < 0.0:
        raise ValueError("Depth weighting must be a finite non-negative value.")
    x_in = np.asarray(data_v, dtype=np.float64)
    if x_in.ndim != 2 or x_in.shape[0] == 0 or not np.all(np.isfinite(x_in)):
        raise ValueError("Input EEG must be a non-empty finite 2D float64 array (n_samples, n_channels).")

    bundle = fwd_bundle if fwd_bundle is not None else _build_template_forward_operator_unchecked(
        channel_names, asset_dir or _default_asset_dir(), sfreq_hz=sfreq_hz
    )
    canonical = tuple(bundle["canonical_channels"])
    _, requested_canonical, excluded = resolve_template_channels(channel_names)
    if excluded or set(requested_canonical) != set(canonical):
        raise ValueError("Forward bundle channel identity does not match the requested channel snapshot.")
    bundle_sfreq = float(bundle.get("sfreq_hz", float("nan")))
    if not np.isfinite(bundle_sfreq) or not np.isclose(bundle_sfreq, sfreq_hz, rtol=0.0, atol=1e-9):
        raise ValueError("Forward bundle sampling frequency does not match the input sampling frequency.")
    if x_in.shape[1] != len(canonical):
        raise ValueError(f"Channel count mismatch: data has {x_in.shape[1]}, expected {len(canonical)}.")
    sensor_order = [requested_canonical.index(name) for name in canonical]

    info_proj = bundle["info_proj"]
    fwd_surf = bundle["fwd_surf"]
    manifest_sha = str(bundle["manifest_sha256"])

    # Explicitly apply the common average-reference projector to measured data.
    evoked = mne.EvokedArray(np.ascontiguousarray(x_in[:, sensor_order].T), info_proj, verbose="ERROR")
    evoked.apply_proj(verbose="ERROR")
    lambda2 = 1.0 / float(snr * snr)

    if noise_cov is None:
        inv_key = (manifest_sha, canonical, float(sfreq_hz), float(loose), float(depth),
                   noise_cov_source, method, lambda2, evoked.nave)
        with _CACHE_LOCK:
            inv = _INVERSE_CACHE.get(inv_key)
            if inv is not None:
                _INVERSE_CACHE.move_to_end(inv_key)
        if inv is None:
            with _get_key_lock(("inv", inv_key)):
                with _CACHE_LOCK:
                    inv = _INVERSE_CACHE.get(inv_key)
                    if inv is not None:
                        _INVERSE_CACHE.move_to_end(inv_key)
                if inv is None:
                    check_cancelled()
                    cov = mne.make_ad_hoc_cov(info_proj, verbose="ERROR")
                    inv = mne.minimum_norm.make_inverse_operator(
                        info_proj, fwd_surf, cov, loose=float(loose), depth=float(depth), verbose="ERROR"
                    )
                    # Prepare only a private, newly built operator before publishing it.
                    check_cancelled()
                    inv = mne.minimum_norm.prepare_inverse_operator(
                        inv, evoked.nave, lambda2, method, copy=False, verbose="ERROR"
                    )
                    check_cancelled()
                    with _CACHE_LOCK:
                        _INVERSE_CACHE[inv_key] = inv
                        _INVERSE_CACHE.move_to_end(inv_key)
                        while len(_INVERSE_CACHE) > MAX_INVERSE_CACHE:
                            _INVERSE_CACHE.popitem(last=False)
    else:
        check_cancelled()
        cov_arr = np.asarray(noise_cov, dtype=np.float64)
        if cov_arr.shape != (len(canonical), len(canonical)) or not np.all(np.isfinite(cov_arr)):
            raise ValueError("Invalid noise covariance matrix shape or values.")
        cov_arr = cov_arr[np.ix_(sensor_order, sensor_order)]
        proj = build_average_reference_projector(len(canonical))
        cov_proj = 0.5 * ((proj @ cov_arr @ proj.T) + (proj @ cov_arr @ proj.T).T)
        cov = mne.Covariance(cov_proj, list(canonical), [], [], 1, verbose="ERROR")
        inv = mne.minimum_norm.make_inverse_operator(
            info_proj, fwd_surf, cov, loose=float(loose), depth=float(depth), verbose="ERROR"
        )

    check_cancelled()
    stc = mne.minimum_norm.apply_inverse(
        evoked, inv, lambda2=lambda2, method=method, prepared=noise_cov is None, verbose="ERROR"
    )
    check_cancelled()
    scores = np.abs(np.asarray(stc.data, dtype=np.float64))
    if not np.all(np.isfinite(scores)):
        raise ValueError("Inverse solver produced non-finite cortical estimates.")

    lh_nuse = int(bundle["lh_nuse"])
    rh_nuse = int(bundle["rh_nuse"])
    src_rr_mri = np.asarray(bundle["src_rr_mri"], dtype=np.float64)
    mean_scores = np.mean(scores, axis=1)
    peak_global = int(np.argmax(mean_scores))
    peak_hemi = "lh" if peak_global < lh_nuse else "rh"
    peak_hemi_idx = peak_global if peak_global < lh_nuse else peak_global - lh_nuse
    peak_pos_mm = tuple(float(v * 1000.0) for v in src_rr_mri[peak_global])
    frame_peaks = tuple(
        (float(x), float(y), float(z))
        for x, y, z in src_rr_mri[np.argmax(scores, axis=0)] * 1000.0
    )
    dists_mm = np.linalg.norm(src_rr_mri - src_rr_mri[peak_global], axis=1) * 1000.0
    weights_sq = mean_scores * mean_scores
    sd_mm = float(np.sqrt(np.sum(weights_sq * (dists_mm ** 2)) / max(float(np.sum(weights_sq)), 1e-30)))

    return SourceEstimateResult(
        scores=scores,
        canonical_channels=tuple(requested_canonical),
        lh_vertex_count=lh_nuse,
        rh_vertex_count=rh_nuse,
        peak_vertex_global=peak_global,
        peak_hemi=peak_hemi,
        peak_vertex_hemi=peak_hemi_idx,
        peak_position_mm=(peak_pos_mm[0], peak_pos_mm[1], peak_pos_mm[2]),
        frame_peak_positions_mm=frame_peaks,
        coordinate_frame="fsaverage_mri",
        vertex_mapping_id=DISPLAY_VERTEX_MAPPING_ID,
        display_surface_sha256=APPROVED_DISPLAY_SURFACE_SHA256,
        peak_value=float(mean_scores[peak_global]),
        spatial_dispersion_mm=sd_mm,
        method=method,
        snr=float(snr),
        loose=float(loose),
        depth=float(depth),
        noise_cov_source=noise_cov_source,
        manifest_sha256=manifest_sha,
    )


def _require_approved_assets(asset_dir: Path | str | None) -> None:
    """Block production calls until the release-pinned assets and evidence pass."""
    status = inspect_offline_source_model_assets(asset_dir)
    if status.get("available") is not True:
        raise SourceLocalizationUnavailableError(
            str(status.get("code", "SOURCE_MODEL_ASSETS_UNAVAILABLE")),
            str(status.get("message", "源定位资产或科研验证门禁未通过。")),
        )
