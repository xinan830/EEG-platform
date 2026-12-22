"""Prepare auxiliary references, broadband ICA fit copy, and identity-bound removal."""

from __future__ import annotations

import hashlib
import json

from contextlib import contextmanager
import numpy as np

from app.scientific.artifact_removal import apply_offline_artifact_removal, fit_ica_model
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.contracts.preprocessing import ScientificFilterSpec
from app.scientific.ica_classifier import ICLABEL_MIN_SFREQ_HZ, compute_ica_fit_bandpass_hz
from app.scientific.primitives import filter_clean_segments
from app.services.preprocessing.artifact_references import prepare_artifact_references
from app.services.preprocessing.ica_review_cache import compute_recording_ica_fit_fingerprint
from app.services.preprocessing.ica_review_decision import validate_ica_application_decision
from app.services.preprocessing.mapped_arrays import MappedArrays


@contextmanager
def prepare_broadband_ica_fit_matrix(
    recordings,
    recording,
    *,
    target: np.ndarray,
    names: tuple[str, ...],
    sfreq: float,
    filters: ScientificFilterSpec,
    bad_spec,
    spec,
    owner,
    raw_source: np.ndarray | None = None,
    session=None,
    check_cancelled=lambda: None,
):
    """Build temporary broadband (1–100 Hz, synced notch) ICA fit copy sharing target's NaN mask."""
    fit_low_hz, fit_high_hz, fit_limited = compute_ica_fit_bandpass_hz(
        sfreq, main_low_hz=filters.low_hz, main_high_hz=filters.high_hz,
    )
    if float(sfreq) < ICLABEL_MIN_SFREQ_HZ:
        yield None, (float(filters.low_hz), float(filters.high_hz)), True
        return

    block_samples = max(1, min(65536, (8 * 1024**2) // max(8, 8 * len(names))))
    opened_session = None
    allocated_source = None
    broadband = None
    try:
        src = raw_source
        if src is None:
            active_session = session
            if active_session is None:
                ref_channels = (*spec.eog_channels, *spec.ecg_channels)
                ref_opts = {"artifact_reference_channels": ref_channels} if ref_channels else {}
                active_session = (
                    recordings.open_access_session(recording, **ref_opts)
                    if bad_spec is None or not bad_spec.is_active
                    else recordings.open_access_session(recording, bad_channel_spec=bad_spec, **ref_opts)
                )
                opened_session = active_session
            allocated_source = owner.allocate(target.shape)
            for start in range(0, len(target), block_samples):
                check_cancelled()
                stop = min(start + block_samples, len(target))
                allocated_source[start:stop] = active_session.read_samples(
                    start, stop, names, check_cancelled=check_cancelled,
                ).values_v
            src = allocated_source
        # ICA must never filter through samples excluded by the reviewed input.
        # Mask every channel in a rejected row before resetting filter state.
        masked_source = owner.allocate(target.shape)
        try:
            for start in range(0, len(target), block_samples):
                check_cancelled()
                stop = min(start + block_samples, len(target))
                block = np.array(src[start:stop], copy=True)
                valid = np.all(np.isfinite(target[start:stop]), axis=1)
                block[~valid] = np.nan
                masked_source[start:stop] = block
            broadband = owner.allocate(target.shape)
            filter_clean_segments(
                masked_source, broadband, sfreq, allocate=owner.allocate,
                low_hz=fit_low_hz, high_hz=fit_high_hz, notch_hz=filters.notch_hz, notch_q=filters.notch_q,
                check_cancelled=check_cancelled, release=owner.release,
            )
        finally:
            owner.release(masked_source)
        if allocated_source is not None:
            owner.release(allocated_source)
            allocated_source = None
        for start in range(0, len(target), block_samples):
            check_cancelled()
            stop = min(start + block_samples, len(target))
            invalid = ~np.isfinite(target[start:stop])
            if np.any(invalid):
                chunk = broadband[start:stop]
                chunk[invalid] = np.nan
        yield broadband, (fit_low_hz, fit_high_hz), fit_limited
    finally:
        if broadband is not None:
            owner.release(broadband)
        if allocated_source is not None:
            owner.release(allocated_source)
        if opened_session is not None:
            opened_session.close()


def apply_prepared_removal(
    recordings, recording, session, target, names, spec, *,
    filters: ScientificFilterSpec, bad_spec, artifact_spec,
    owner, check_cancelled, raw_source=None, fit_validity_mask_sha256: str | None = None,
):
    cache = getattr(recordings, "ica_review_cache", None)
    reviewed = cache.require_reviewed_model(recording.id, spec) if spec.method == "ica_infomax" else None
    decision = None
    if reviewed is not None:
        decision = cache.get_review_decision(recording.id, spec.ica_fit_fingerprint)
        validate_ica_application_decision(recording.id, spec, decision)
    with prepare_artifact_references(recordings, recording, spec, sample_count=session.sample_count,
            sfreq=session.sampling_rate_hz, filters=filters, allocate=owner.allocate,
            release=owner.release, check_cancelled=check_cancelled,
            rejected_rows=(~np.all(np.isfinite(target), axis=1)
                           if filters.scope == "contiguous_clean_segments" else None)) as references:
        fitted, fingerprint, reused = None, None, False
        if spec.method == "ica_infomax":
            is_fallback = getattr(reviewed, "fit_sampling_strategy", None) == "full_fallback_non_converged"
            fingerprint = compute_recording_ica_fit_fingerprint(
                identity=session.identity,
                channel_names=names,
                sampling_rate_hz=session.sampling_rate_hz,
                sample_count=session.sample_count,
                fit_valid_rows=np.all(np.isfinite(target), axis=1),
                low_hz=filters.low_hz,
                high_hz=filters.high_hz,
                notch_hz=filters.notch_hz,
                notch_q=filters.notch_q,
                bad_channel_spec=bad_spec,
                artifact_rejection_spec=artifact_spec,
                removal_spec=spec,
                override_sampling_strategy=("full_fallback_non_converged" if is_fallback else None),
                fit_segment_count=(reviewed.fit_segment_count if is_fallback else None),
                fit_segment_intervals_sha256=(reviewed.fit_segment_intervals_sha256 if is_fallback else None),
            )
            if spec.ica_fit_fingerprint and fingerprint != spec.ica_fit_fingerprint:
                raise IcaReviewError(
                    "ICA_FIT_FINGERPRINT_MISMATCH",
                    "当前导联、信号或预处理设置与已审查的 ICA 输入不一致，请按当前配置重新审查。",
                )
            fitted, reused = reviewed, True
        result = apply_offline_artifact_removal(target, session.sampling_rate_hz, names, spec,
            prefitted_ica=fitted, ica_fit_fingerprint=fingerprint, references=references)
        evidence = result.to_evidence()
        evidence["ica_model_reused"] = reused
        if decision is not None:
            canonical = json.dumps(decision, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            evidence["decision_digest"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return result.data_v, evidence


def prepare_reviewed_ica(
    recordings,
    recording,
    pre_ica,
    spec,
    filters,
    *,
    bad_spec=None,
    signal_provenance=None,
):
    """Shared reference & broadband-fit preparation for whole-recording ICA review and execution."""
    owner = MappedArrays()
    try:
        fit_low_hz, fit_high_hz, _ = compute_ica_fit_bandpass_hz(
            pre_ica.sfreq, main_low_hz=filters.low_hz, main_high_hz=filters.high_hz,
        )
        ref_filters = (
            ScientificFilterSpec(fit_low_hz, fit_high_hz, filters.notch_hz, filters.notch_q,
                                 scope="contiguous_clean_segments")
            if float(pre_ica.sfreq) >= ICLABEL_MIN_SFREQ_HZ else filters
        )
        with prepare_artifact_references(
            recordings,
            recording,
            spec,
            sample_count=len(pre_ica.data),
            sfreq=pre_ica.sfreq,
            filters=ref_filters,
            allocate=owner.allocate,
            release=owner.release,
            rejected_rows=~np.all(np.isfinite(pre_ica.data), axis=1),
        ) as references:
            with prepare_broadband_ica_fit_matrix(
                recordings,
                recording,
                target=pre_ica.data,
                names=tuple(pre_ica.channel_names),
                sfreq=pre_ica.sfreq,
                filters=filters,
                bad_spec=bad_spec,
                spec=spec,
                owner=owner,
            ) as (fit_values, fit_band, fit_limited):
                return fit_ica_model(
                    pre_ica.data,
                    pre_ica.sfreq,
                    pre_ica.channel_names,
                    spec,
                    references=references,
                    fit_values_v=fit_values,
                    signal_provenance=signal_provenance,
                    fit_bandpass_hz=fit_band,
                    fit_band_limited_by_nyquist=fit_limited,
                    fit_notch_hz=filters.notch_hz,
                )
    finally:
        owner.close()
