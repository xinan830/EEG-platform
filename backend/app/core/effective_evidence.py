"""Canonical input digest and effective evidence v1 builder for analysis responses."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping, Sequence

EFFECTIVE_EVIDENCE_SCHEMA_VERSION = "effective-evidence-v1"


def compute_canonical_input_digest(payload: Mapping[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest preserving array order and ignoring UI/request ids."""
    serialized = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def build_effective_evidence_v1(
    *,
    recording_id: str,
    source_sha256: str | None,
    algorithm_id: str,
    algorithm_version: str,
    requested_start_s: float,
    requested_end_s: float | None,
    effective_start_s: float,
    effective_end_s: float,
    original_sfreq_hz: float,
    effective_sfreq_hz: float,
    effective_channels: Sequence[str],
    selected_reference: str,
    effective_reference: str,
    preprocessing_identity: str,
    band_id: str | None = None,
    low_hz: float | None = None,
    high_hz: float | None = None,
    unit: str = "",
    quality_status: str = "valid",
    excluded_channels: Sequence[str] = (),
    sample_start: int | None = None,
    sample_end: int | None = None,
    effective_clean_duration_s: float | None = None,
    effective_sample_count: int | None = None,
    request_id: str | None = None,
    extra: Mapping[str, Any] | None = None,
    analysis_request: Any = None,
) -> dict[str, Any]:
    """Build a standardized effective_evidence-v1 dictionary for any analysis response."""
    channels_list = [str(ch) for ch in effective_channels]
    excluded_list = [str(ch) for ch in excluded_channels]
    canonical_core: dict[str, Any] = {
        "schema_version": EFFECTIVE_EVIDENCE_SCHEMA_VERSION,
        "recording_id": str(recording_id),
        "source_sha256": str(source_sha256 or ""),
        "algorithm_id": str(algorithm_id),
        "algorithm_version": str(algorithm_version),
        "requested_start_s": round(float(requested_start_s), 6),
        "requested_end_s": round(float(requested_end_s), 6) if requested_end_s is not None else None,
        "effective_start_s": round(float(effective_start_s), 6),
        "effective_end_s": round(float(effective_end_s), 6),
        "sample_start": int(sample_start) if sample_start is not None else None,
        "sample_end": int(sample_end) if sample_end is not None else None,
        "original_sfreq_hz": round(float(original_sfreq_hz), 6),
        "effective_sfreq_hz": round(float(effective_sfreq_hz), 6),
        "effective_clean_duration_s": (
            round(float(effective_clean_duration_s), 6)
            if effective_clean_duration_s is not None
            else round(max(0.0, float(effective_end_s) - float(effective_start_s)), 6)
        ),
        "effective_sample_count": int(effective_sample_count) if effective_sample_count is not None else None,
        "effective_channels": channels_list,
        "excluded_channels": excluded_list,
        "selected_reference": str(selected_reference),
        "effective_reference": str(effective_reference),
        "preprocessing_identity": str(preprocessing_identity),
        "band_id": band_id,
        "low_hz": round(float(low_hz), 6) if low_hz is not None else None,
        "high_hz": round(float(high_hz), 6) if high_hz is not None else None,
        "unit": str(unit),
        "quality_status": str(quality_status),
    }
    if analysis_request is not None:
        # Source identity can be shared when rejection only changes masks.
        # Bind the scientific request separately, without exposing its raw data.
        params = analysis_request.model_dump(mode="json", exclude={"request_id"})
        canonical_core["parameter_sha256"] = compute_canonical_input_digest(params)
        canonical_core["montage_id"] = params.get("montage_id")
        canonical_core["preprocessing_sha256"] = compute_canonical_input_digest({
            key: params.get(key) for key in ("preprocessing", "low_hz", "high_hz", "notch_hz")
        })
    if extra:
        canonical_core["extra"] = dict(extra)
    digest_core = dict(canonical_core)
    # A content hash is the stable recording identity. The allocated database
    # recording id remains visible in the evidence payload but must not change
    # the scientific digest when the same source is imported into a fresh store.
    if canonical_core["source_sha256"]:
        digest_core.pop("recording_id", None)
    digest = compute_canonical_input_digest(digest_core)
    return {
        **canonical_core,
        "input_digest": digest,
        "request_id": request_id,
    }
