"""Encoding helpers for per-window evidence stored alongside dynamic results."""

import json
from typing import Any, Iterable

import numpy as np
import pydantic_core

_EVIDENCE_ENCODER = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), sort_keys=True)
_TO_JSON = pydantic_core.to_json
_RBP_EVIDENCE_STORAGE_KEY = "__window_evidence_storage__"
_RBP_EVIDENCE_STORAGE_V1 = "rbp-channel-quality-dedup-v1"
_RBP_EVIDENCE_STORAGE_V2 = "rbp-compact-spectrum-v2"
_RBP_SPECTRUM_ARRAY = "__window_evidence_psd"


def _encode_one_evidence(evidence: Any) -> bytes:
    try:
        return _TO_JSON(evidence)
    except (TypeError, ValueError):
        return _EVIDENCE_ENCODER.encode(evidence).encode("utf-8")


def encode_window_evidence(windows: Iterable[Any], *, compact_spectral_evidence: bool = False) -> np.ndarray:
    """Store compact UTF-8 JSON rows; callers opt into spectral evidence deduplication."""
    return np.asarray([
        _encode_one_evidence(_compact_rbp_evidence(window.evidence) if compact_spectral_evidence else window.evidence)
        for window in windows
    ])


def encode_window_evidence_arrays(
    windows: Iterable[Any], *, compact_spectral_evidence: bool = False,
) -> dict[str, np.ndarray]:
    """Keep per-window PSD as a numeric matrix when the algorithm declares compact storage."""
    items = list(windows)
    if compact_spectral_evidence and items:
        rows: list[bytes] = []
        spectra: list[list[float]] = []
        for window in items:
            evidence = window.evidence
            spectral = evidence.get("spectral_evidence") if isinstance(evidence, dict) else None
            psd = spectral.get("psd_uV2_per_hz") if isinstance(spectral, dict) else None
            if not isinstance(psd, list) or not all(value is None or isinstance(value, (int, float)) for value in psd):
                break
            spectra.append([float(value) if value is not None else float("nan") for value in psd])
            compact = _compact_rbp_evidence(evidence, omit_psd=True)
            rows.append(_encode_one_evidence(compact))
        else:
            if len({len(row) for row in spectra}) == 1:
                return {
                    "window_evidence_json": np.asarray(rows),
                    _RBP_SPECTRUM_ARRAY: np.asarray(spectra, dtype=np.float64),
                }
    return {"window_evidence_json": encode_window_evidence(items, compact_spectral_evidence=compact_spectral_evidence)}


def decode_window_evidence(value: Any, psd_values: Any = None) -> list[dict[str, Any]]:
    """Read UTF-8 rows and legacy Unicode or scalar JSON-list artifacts."""
    array = np.asarray(value)
    if array.ndim == 0:
        decoded = json.loads(_evidence_text(array.item()))
        if isinstance(decoded, dict):
            decoded = [decoded]
        elif isinstance(decoded, list):
            decoded = [item for item in decoded if isinstance(item, dict)]
        else:
            decoded = []
    else:
        decoded = [json.loads(_evidence_text(item)) for item in array.reshape(-1)]
    psd_array = np.asarray(psd_values) if psd_values is not None else None
    if psd_array is not None and psd_array.ndim > 1 and psd_array.shape[0] != len(decoded):
        raise ValueError("window evidence PSD rows do not match evidence rows")
    if psd_array is not None and psd_array.ndim == 1 and len(decoded) > 1:
        raise ValueError("window evidence PSD matrix is missing its row dimension")
    restored = []
    for index, item in enumerate(decoded):
        if not isinstance(item, dict):
            continue
        row = None
        if psd_array is not None and psd_array.ndim:
            row = psd_array[index] if psd_array.ndim > 1 else psd_array
        restored.append(_restore_rbp_evidence(item, row))
    return restored


def _compact_rbp_evidence(evidence: Any, *, omit_psd: bool = False) -> Any:
    """Remove redundant RBP fields while preserving the public decoded shape."""
    if not isinstance(evidence, dict):
        return evidence
    spectral = evidence.get("spectral_evidence")
    if not isinstance(spectral, dict):
        return evidence
    quality = spectral.get("quality")
    channel_quality = spectral.get("channel_quality")
    deduplicate_quality = (
        isinstance(quality, dict)
        and isinstance(channel_quality, dict)
        and quality.get("by_channel") is channel_quality
    )
    if not deduplicate_quality and not omit_psd:
        return evidence
    if omit_psd and "psd_uV2_per_hz" not in spectral:
        return evidence

    compact = dict(evidence)
    compact_spectral = dict(spectral)
    if deduplicate_quality:
        compact_quality = dict(quality)
        compact_quality.pop("by_channel")
        compact_spectral["quality"] = compact_quality
        extensions = evidence.get("extensions")
        if isinstance(extensions, dict):
            duplicate = extensions.get("channel_quality")
            if isinstance(duplicate, dict) and duplicate.get("by_channel") is channel_quality:
                compact_extensions = dict(extensions)
                compact_extensions.pop("channel_quality")
                compact["extensions"] = compact_extensions
    if omit_psd:
        compact_spectral.pop("psd_uV2_per_hz", None)
    compact["spectral_evidence"] = compact_spectral
    compact[_RBP_EVIDENCE_STORAGE_KEY] = _RBP_EVIDENCE_STORAGE_V2 if omit_psd else _RBP_EVIDENCE_STORAGE_V1
    return compact


def _restore_rbp_evidence(evidence: dict[str, Any], psd_values: Any = None) -> dict[str, Any]:
    version = evidence.pop(_RBP_EVIDENCE_STORAGE_KEY, None)
    if version not in {_RBP_EVIDENCE_STORAGE_V1, _RBP_EVIDENCE_STORAGE_V2}:
        return evidence
    spectral = evidence.get("spectral_evidence")
    if not isinstance(spectral, dict):
        if version == _RBP_EVIDENCE_STORAGE_V2:
            raise ValueError("compact RBP evidence has no spectral evidence")
        return evidence
    if version == _RBP_EVIDENCE_STORAGE_V2:
        if psd_values is None:
            raise ValueError("compact RBP evidence is missing its PSD row")
        values = np.asarray(psd_values, dtype=np.float64)
        spectral["psd_uV2_per_hz"] = [
            float(value) if np.isfinite(value) else None for value in values
        ]
    channel_quality = spectral.get("channel_quality")
    quality = spectral.get("quality")
    if isinstance(channel_quality, dict) and isinstance(quality, dict):
        quality["by_channel"] = channel_quality
    extensions = evidence.get("extensions")
    if isinstance(channel_quality, dict) and isinstance(extensions, dict):
        extensions["channel_quality"] = {"by_channel": channel_quality}
    return evidence


def _evidence_text(value: Any) -> str:
    if isinstance(value, (bytes, np.bytes_)):
        return bytes(value).decode("utf-8")
    return str(value)
