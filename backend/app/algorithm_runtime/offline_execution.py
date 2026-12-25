"""Shared contract for offline execution modes and scientific cache identity."""

from __future__ import annotations

from typing import Any, Literal

from app.algorithm_runtime.contracts import DYNAMIC_ANALYSIS_RESULT_CONTRACT_VERSION
from app.core.provenance import canonical_json, sha256_bytes, sha256_json


OfflineExecutionMode = Literal["full", "on_demand"]
OFFLINE_EXECUTION_CONTRACT_VERSION = "offline-analysis-v1"
SCIENTIFIC_CACHE_CONTRACT_VERSION = "scientific-analysis-cache-v1"


def _normalize_allocation_identities(value: Any, parent_key: str = "") -> Any:
    """Remove storage allocation ids when a stable montage fingerprint exists."""
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if key == "analysis_montage_id" and _has_stable_fingerprint(value.get("analysis_montage_fingerprint")):
                continue
            if key == "montage_id" and _has_stable_fingerprint(value.get("montage_fingerprint")):
                continue
            if (parent_key == "analysis_montage" and key in {"id", "source_profile_id"}
                    and _has_stable_fingerprint(value.get("fingerprint"))):
                continue
            normalized[key] = _normalize_allocation_identities(item, key)
        return normalized
    if isinstance(value, list):
        return [_normalize_allocation_identities(item, parent_key) for item in value]
    if isinstance(value, tuple):
        return tuple(_normalize_allocation_identities(item, parent_key) for item in value)
    return value


def _has_stable_fingerprint(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def scientific_context_snapshot(
    *,
    sampling_rate_hz: float,
    signal_mapping: dict[str, Any],
    reference: dict[str, Any],
    filters: dict[str, Any],
    quality_rules: dict[str, Any],
    window: dict[str, Any],
    window_policy_version: str = "",
    reset_origin_sample: int = 0,
) -> dict[str, Any]:
    """Return the normalized execution context that affects EEG values.

    The user-facing algorithm config is not sufficient identity for a result:
    sampling metadata, signal projection, preprocessing, quality gates, and
    window semantics all change the scientific meaning of the same parameters.
    """

    normalized_signal_mapping = dict(signal_mapping)
    signal_source = normalized_signal_mapping.get("signal_source")
    if isinstance(signal_source, dict):
        normalized_signal_mapping["signal_source"] = {
            key: value for key, value in signal_source.items() if key != "montage_label"
        }

        # Both full runs and on-demand windows may persist terminal role failures.
        # Only invalidate snapshots containing named channel-reference formulas.
        if any(isinstance(row, dict) and str(row.get("negative_kind", "")).casefold() == "channel"
               for row in signal_source.get("formulas") or ()):
            normalized_signal_mapping["electrode_role_policy"] = "verified-common-negative-v1"

    context = {
        "sampling_rate_hz": float(sampling_rate_hz),
        "signal_mapping": normalized_signal_mapping,
        "reference": dict(reference),
        "filters": dict(filters),
        "quality_rules": dict(quality_rules),
        "window": dict(window),
        "window_policy_version": str(window_policy_version),
    }
    if type(reset_origin_sample) is not int or reset_origin_sample < 0:
        raise ValueError("reset origin must be a non-negative integer sample")
    normalized_context = _normalize_allocation_identities(context)
    context["replay_context"] = {
        "reset_origin_sample": reset_origin_sample,
        "context_identity": sha256_json({
            "reset_origin_sample": reset_origin_sample,
            "scientific_context": normalized_context,
            "window_policy_version": str(window_policy_version),
        }),
    }
    return context


def scientific_configuration_sha256(
    config: dict[str, Any], context: dict[str, Any],
) -> str:
    """Hash the auditable execution configuration exposed to callers."""

    return sha256_bytes(scientific_configuration_json(config, context).encode("utf-8"))


def scientific_cache_configuration_sha256(
    config: dict[str, Any], context: dict[str, Any],
) -> str:
    """Hash scientific inputs after removing only storage allocation identities.

    The public configuration snapshot keeps database ids for auditability. Cache
    identity uses the corresponding immutable fingerprints so the same source
    imported into another disposable database reuses the same scientific key.
    """

    return sha256_bytes(_scientific_configuration_json(config, context, normalize_allocations=True).encode("utf-8"))


def scientific_configuration_json(
    config: dict[str, Any], context: dict[str, Any],
) -> str:
    """Return the canonical, auditable input whose bytes define the digest."""

    return _scientific_configuration_json(config, context, normalize_allocations=False)


def _scientific_configuration_json(
    config: dict[str, Any], context: dict[str, Any], *, normalize_allocations: bool,
) -> str:

    # Implementation identity is persisted as an audit snapshot, while the
    # resolved Definition digest already binds it into the scientific cache key.
    # Exclude that duplicate metadata so full and on-demand callers with the
    # same scientific parameters share one configuration identity.
    normalized_config = _normalize_allocation_identities({
        key: value for key, value in config.items() if key != "implementation_identity"
    }) if normalize_allocations else {
        key: value for key, value in config.items() if key != "implementation_identity"
    }
    normalized_context = _normalize_allocation_identities(context) if normalize_allocations else dict(context)
    return canonical_json({
        "scientific_configuration_contract": "scientific-config-v1",
        "config": normalized_config,
        "context": normalized_context,
    })


def scientific_cache_key(
    *,
    source_sha256: str,
    definition_sha256: str,
    config_sha256: str,
    implementation_build: str,
    actual_range: dict[str, float],
) -> str:
    """Return one mode-independent identity for the scientific computation.

    The execution strategy is intentionally absent: a full Run and an
    on-demand window with the same source, definition, config, build, and
    recording-relative range are scientifically interchangeable.
    """

    return sha256_json({
        "cache_contract": SCIENTIFIC_CACHE_CONTRACT_VERSION,
        "source_sha256": source_sha256,
        "definition_sha256": definition_sha256,
        "config_sha256": config_sha256,
        "implementation_build": implementation_build,
        "actual_range": actual_range,
    })


def execution_provenance(
    mode: OfflineExecutionMode,
    *,
    cache_key: str,
    reused_window_count: int = 0,
    cache_miss_reasons: dict[str, int] | None = None,
    result_scope: str | None = None,
    served_from: str | None = None,
    coverage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Describe how a result was produced without changing its values."""

    resolved_scope = result_scope or ("full_run" if mode == "full" else "window")
    resolved_source = served_from or ("full_computation" if mode == "full" else "on_demand_computation")
    provenance_id = sha256_json({
        "cache_key": cache_key,
        "producer_mode": mode,
        "result_scope": resolved_scope,
        "served_from": resolved_source,
        "coverage": dict(coverage or {}),
    })
    payload = {
        "contract_version": OFFLINE_EXECUTION_CONTRACT_VERSION,
        "execution_mode": mode,
        "scientific_cache_key": cache_key,
        "reused_on_demand_window_count": int(reused_window_count),
        "cache_miss_reasons": dict(cache_miss_reasons or {}),
        "producer_mode": mode,
        "result_scope": resolved_scope,
        "served_from": resolved_source,
        "provenance_id": provenance_id,
    }
    if coverage is not None:
        payload["coverage"] = dict(coverage)
    return payload


def official_definition_sha256(
    *,
    definition_id: str,
    definition_version: str,
    definition_digest: str,
    algorithm_id: str,
    scientific_version: str,
    implementation_identity: str,
    result_contract_version: str = DYNAMIC_ANALYSIS_RESULT_CONTRACT_VERSION,
) -> str:
    """Build the same resolved official Definition digest in both APIs."""

    # The database definition id is an allocation address. The immutable
    # definition digest, version, algorithm and implementation bind the
    # scientific contract across disposable stores.
    return sha256_json({
        "kind": "official_algorithm",
        "definition_version": definition_version,
        "definition_digest": definition_digest,
        "algorithm_id": algorithm_id,
        "scientific_version": scientific_version,
        "implementation_identity": implementation_identity,
        "result_contract_version": result_contract_version,
    })
