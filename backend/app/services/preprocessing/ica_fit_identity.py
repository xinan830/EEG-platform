"""Identity helpers for reviewable ICA models."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Sequence

import numpy as np

from app.scientific.contracts.preprocessing import ArtifactRejectionSpec, ArtifactRemovalSpec, BadChannelSpec
from app.scientific.contracts.preprocessing import ARTIFACT_DETECTION_VERSION
from app.scientific.ica_classifier import (
    ICA_DEFAULT_MAX_ITER,
    compute_ica_fit_bandpass_hz,
    get_iclabel_runtime_metadata,
)
from app.scientific.ica_fit_sampling import ICA_FIT_SAMPLING_VERSION, build_ica_fit_sampling_plan


def _valid_rows_sha256(valid_rows: Sequence[bool], sample_count: int) -> str:
    mask = np.asarray(valid_rows, dtype=np.bool_)
    if mask.ndim != 1 or mask.size != int(sample_count):
        raise ValueError("ICA fit-validity mask must match the recording sample count")
    return hashlib.sha256(mask.tobytes()).hexdigest()


def compute_ica_fit_fingerprint(
    *,
    recording_id: str,
    source_sha256: str,
    signal_view_sha256: str | None,
    channel_names: Sequence[str],
    sampling_rate_hz: float,
    sample_count: int,
    low_hz: float,
    high_hz: float,
    notch_hz: float | None,
    notch_q: float = 30.0,
    bad_channel_spec: BadChannelSpec | None,
    artifact_rejection_spec: ArtifactRejectionSpec | None,
    removal_spec: ArtifactRemovalSpec,
    fit_low_hz: float | None = None,
    fit_high_hz: float | None = None,
    fit_validity_mask_sha256: str | None = None,
    classifier_version: str | None = None,
    onnxruntime_version: str | None = None,
    iclabel_model_sha256: str | None = None,
    recommendation_rule_version: str | None = None,
    ica_max_iter: int = ICA_DEFAULT_MAX_ITER,
    fit_sampling_strategy: str | None = None,
    fit_segment_count: int | None = None,
    fit_segment_intervals_sha256: str | None = None,
) -> str:
    """Fingerprint the actual ICA fit contract, independent of downstream output filters.

    Effective fit bands and the exact finite-row mask are included. Main analysis
    bands are retained as arguments for callers but do not identify the fitted
    unmixing matrix when they produce the same effective fit input.
    """
    norm_bad = bad_channel_spec.normalized() if bad_channel_spec is not None else BadChannelSpec()
    norm_art = artifact_rejection_spec.normalized() if artifact_rejection_spec is not None else ArtifactRejectionSpec()
    norm_rem = removal_spec.normalized()
    channel_keys = {str(ch).casefold() for ch in channel_names}
    has_external_scoring_reference = bool(norm_rem.ecg_channels) or any(
        ch.casefold() not in channel_keys for ch in norm_rem.eog_channels
    )
    payload = json.dumps(
        {
            "version": "ica-fit-v9-stratified-fit",
            "ica_extended": True,
            "ica_max_iter": int(ica_max_iter),
            "ica_fit_sampling_version": ICA_FIT_SAMPLING_VERSION,
            "ica_fit_sampling_mode": norm_rem.ica_fit_sampling_mode,
            "fit_sampling_strategy": fit_sampling_strategy,
            "fit_segment_count": fit_segment_count,
            "fit_segment_intervals_sha256": fit_segment_intervals_sha256,
            "artifact_detection_version": ARTIFACT_DETECTION_VERSION if norm_art.is_active else None,
            "recording_id": str(recording_id),
            "source_sha256": str(source_sha256),
            "signal_view_sha256": str(signal_view_sha256 or ""),
            "channels": [str(ch) for ch in channel_names],
            "sampling_rate_hz": round(float(sampling_rate_hz), 6),
            "sample_count": int(sample_count),
            "fit_low_hz": None if fit_low_hz is None else round(float(fit_low_hz), 6),
            "fit_high_hz": None if fit_high_hz is None else round(float(fit_high_hz), 6),
            "fit_validity_mask_sha256": fit_validity_mask_sha256,
            # Dedicated EOG/ECG scoring uses the effective ICA fit-band reference
            # signals, so downstream analysis cutoffs (e.g. 40 Hz vs 50 Hz) match.
            "reference_scoring_band_hz": (
                [
                    round(float(fit_low_hz if fit_low_hz is not None else low_hz), 6),
                    round(float(fit_high_hz if fit_high_hz is not None else high_hz), 6),
                ]
                if has_external_scoring_reference else None
            ),
            "classifier_version": classifier_version,
            "onnxruntime_version": onnxruntime_version,
            "iclabel_model_sha256": iclabel_model_sha256,
            "recommendation_rule_version": recommendation_rule_version,
            "notch_hz": None if notch_hz is None else round(float(notch_hz), 6),
            "notch_q": round(float(notch_q), 6),
            "bad_channels": norm_bad.fingerprint(),
            "artifact_rejection": norm_art.fingerprint(),
            "eog_channels": sorted(ch.casefold() for ch in norm_rem.eog_channels),
            "eog_channel_source": norm_rem.eog_channel_source,
            "ecg_channels": sorted(ch.casefold() for ch in norm_rem.ecg_channels),
            "allow_frontal_eog_proxy": bool(norm_rem.allow_frontal_eog_proxy),
            "ica_n_components": norm_rem.ica_n_components,
            "ica_eog_threshold": round(float(norm_rem.ica_eog_threshold), 6),
            "random_state": int(norm_rem.random_state),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def compute_recording_ica_fit_fingerprint(
    *,
    identity: Any,
    channel_names: Sequence[str],
    sampling_rate_hz: float,
    sample_count: int,
    fit_valid_rows: Sequence[bool] | None = None,
    fit_validity_mask_sha256: str | None = None,
    low_hz: float,
    high_hz: float,
    notch_hz: float | None,
    notch_q: float = 30.0,
    bad_channel_spec: BadChannelSpec | None,
    artifact_rejection_spec: ArtifactRejectionSpec | None,
    removal_spec: ArtifactRemovalSpec,
    override_sampling_strategy: str | None = None,
    fit_segment_count: int | None = None,
    fit_segment_intervals_sha256: str | None = None,
) -> str:
    """Build one shared fingerprint from the effective fit band and validity mask."""
    fit_low_hz, fit_high_hz, _ = compute_ica_fit_bandpass_hz(
        sampling_rate_hz, main_low_hz=low_hz, main_high_hz=high_hz,
    )
    meta = get_iclabel_runtime_metadata()
    mask_sha256 = (
        fit_validity_mask_sha256
        if fit_validity_mask_sha256 is not None
        else (_valid_rows_sha256(fit_valid_rows, sample_count) if fit_valid_rows is not None else None)
    )
    if mask_sha256 is None:
        raise ValueError("ICA fit-validity mask or digest is required")
    strategy = override_sampling_strategy
    seg_count = fit_segment_count
    seg_sha = fit_segment_intervals_sha256
    if strategy is None and fit_valid_rows is not None:
        plan = build_ica_fit_sampling_plan(
            np.asarray(fit_valid_rows, dtype=np.bool_), sampling_rate_hz, len(channel_names),
            mode=removal_spec.normalized().ica_fit_sampling_mode,
        )
        strategy, seg_count, seg_sha = plan.strategy, len(plan.intervals), plan.intervals_sha256
    return compute_ica_fit_fingerprint(
        recording_id=identity.recording_id,
        source_sha256=identity.source_sha256,
        signal_view_sha256=identity.signal_view_sha256,
        channel_names=channel_names,
        sampling_rate_hz=sampling_rate_hz,
        sample_count=sample_count,
        low_hz=low_hz,
        high_hz=high_hz,
        notch_hz=notch_hz,
        notch_q=notch_q,
        bad_channel_spec=bad_channel_spec,
        artifact_rejection_spec=artifact_rejection_spec,
        removal_spec=removal_spec,
        fit_low_hz=fit_low_hz,
        fit_high_hz=fit_high_hz,
        fit_validity_mask_sha256=mask_sha256,
        classifier_version=meta["classifier_version"] or "unavailable",
        onnxruntime_version=meta["onnxruntime_version"],
        iclabel_model_sha256=meta["iclabel_model_sha256"],
        recommendation_rule_version=meta["recommendation_rule_version"],
        ica_max_iter=ICA_DEFAULT_MAX_ITER,
        fit_sampling_strategy=strategy,
        fit_segment_count=seg_count,
        fit_segment_intervals_sha256=seg_sha,
    )
