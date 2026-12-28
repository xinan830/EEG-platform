"""Source request cache identity and response annotations."""

from __future__ import annotations

from typing import Any, Sequence

from app.scientific.contracts.source_bands import BandQualityPolicy


def build_source_localization_cache_key(
    *,
    algorithm_version: str,
    model_id: str,
    model_version: str,
    manifest_sha256: str,
    vertex_mapping_id: str,
    display_surface_sha256: str,
    recording_id: str,
    source_identity: str,
    roles_sig: str,
    ordered_channels: Sequence[str],
    verified_reference: str,
    montage_snapshot_sha256: str | None,
    request_payload: dict[str, Any],
) -> str:
    """Build deterministic SHA-256 prefix cache key for a source localization request."""
    import hashlib
    import json

    payload = json.dumps(
        {
            "algo": algorithm_version,
            "model_id": model_id,
            "model_version": model_version,
            "manifest_sha256": manifest_sha256,
            "vertex_mapping_id": vertex_mapping_id,
            "display_surface_sha256": display_surface_sha256,
            "rec": recording_id,
            "src": source_identity,
            "roles": roles_sig,
            "channels": list(ordered_channels),
            "verified_ref": verified_reference,
            "montage_sha": montage_snapshot_sha256 or "",
            "req": request_payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def extract_artifact_removal_metadata(prepared: Any, rem_spec: Any) -> dict[str, Any]:
    """Extract normalized artifact removal & ICA provenance flags from prepared data."""
    rem_ev = getattr(prepared, "artifact_removal_evidence", None) or {}
    rem_method = str(rem_ev.get("method") or (rem_spec.method if rem_spec.is_active else "none"))
    rem_applied = bool(rem_ev.get("applied", False))
    rem_status = rem_ev.get("status")
    return {
        "requested": rem_spec.method if rem_spec.is_active else "none",
        "method": rem_method,
        "applied": rem_applied,
        "reason": str(rem_status) if rem_status and not rem_applied else None,
        "ica_applied": rem_applied and rem_method == "ica_infomax",
        "ica_model_fp": str(rem_ev["ica_fit_fingerprint"]) if rem_ev.get("ica_fit_fingerprint") else None,
        "ica_decision_digest": str(rem_ev["decision_digest"]) if rem_ev.get("decision_digest") else None,
    }


def collect_source_warnings(
    excluded_channels: Sequence[str],
    policy: BandQualityPolicy,
    slots: Sequence[Any],
) -> list[str]:
    """Assemble ordered scientific and data-quality warnings for the response."""
    warnings: list[str] = []
    if excluded_channels:
        warnings.append(f"已排除非皮层/非标准通道：{', '.join(excluded_channels)}")
    warnings.extend(policy.warnings)
    if any(getattr(s, "reason", None) == "FILTER_EDGE_TRANSIENT_GUARD" for s in slots):
        warnings.append(f"窄频带滤波边缘已自动隔离 {policy.edge_trim_s:.2f} s 瞬态过渡区。")
    if any(not getattr(s, "available", False) for s in slots):
        warnings.append("部分采样时刻位于坏段、边缘保护区或无效样本间隙，已保持不可用且未插值填充。")
    return warnings
