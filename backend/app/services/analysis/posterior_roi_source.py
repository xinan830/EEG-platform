"""Service-layer posterior ROI spectral loader supporting Scheme A time-domain virtual Oz."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.algorithms.iapf.posterior_roi import (
    PosteriorRoiPlan,
    resolve_posterior_roi,
    synthesize_posterior_roi_signals,
)
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.primitives import SpectralEstimate, call_spectrum_estimator
from app.scientific.quality import SpectralQualityGateError


def _offline_role_matcher(context: Any):
    recordings = getattr(context, "_recordings", None)
    recording = getattr(context, "_recording", None)
    if recordings is None or recording is None or not hasattr(recordings, "analysis_signal_provenance"):
        return None
    provenance = recordings.analysis_signal_provenance(recording)
    formulas = provenance.get("formulas") if isinstance(provenance, dict) else None
    if not isinstance(formulas, list) or not formulas:
        return None
    by_name = {
        str(row.get("name", "")).strip().casefold(): row
        for row in formulas
        if isinstance(row, dict) and row.get("name")
    }

    def _matches(channel: str, role: str) -> bool:
        entry = by_name.get(str(channel).strip().casefold())
        if entry is None:
            return False
        positive = str(entry.get("positive", "")).strip()
        kind = str(entry.get("negative_kind", "")).strip().casefold()
        negatives = tuple(entry.get("negative_labels") or ())
        return positive.casefold() == role.casefold() and (
            (kind == "originalhardwarereference" and not negatives)
            or (kind == "mean" and len(negatives) >= 2)
        )

    return _matches


def load_posterior_roi_spectrum(
    context: Any,
    *,
    start_s: float,
    window_s: float,
    preferred_channel: str | None = None,
    filter_low_hz: float | None = None,
    filter_high_hz: float | None = None,
    output_low_hz: float = 1.0,
    output_high_hz: float = 30.0,
    notch_hz: float | None = 50.0,
    quality_policy: str = "strict",
) -> tuple[SpectralEstimate, PosteriorRoiPlan]:
    """Load posterior ROI spectrum; synthesize Oz_virtual(t) = 0.5*(O1(t)+O2(t)) when Oz is absent."""
    plan = resolve_posterior_roi(
        context.channel_names,
        preferred_channel=preferred_channel,
        role_matcher=_offline_role_matcher(context),
    )
    default_low, default_high = ANALYSIS_CONTRACT["bandpass_hz"]
    filter_low = float(default_low if filter_low_hz is None else filter_low_hz)
    filter_high = float(default_high if filter_high_hz is None else filter_high_hz)

    if plan.virtual_oz_sources is None:
        estimate = context.load_spectrum(
            start_s=start_s,
            window_s=window_s,
            channels=list(plan.source_channels),
            filter_low_hz=filter_low,
            filter_high_hz=filter_high,
            output_low_hz=float(output_low_hz),
            output_high_hz=float(output_high_hz),
            notch_hz=notch_hz,
            quality_policy=quality_policy,
        )
        estimate.evidence["posterior_roi"] = plan.to_evidence()
        return estimate, plan

    spectral_service = context._spectral_analysis
    recording = context._recording
    filter_low, filter_high, out_low, out_high, requested_start, requested_end = (
        spectral_service._validate_spectrum_request(
            recording,
            start_s=start_s,
            window_s=window_s,
            low_hz=filter_low,
            high_hz=filter_high,
            notch_hz=notch_hz,
            filter_low_hz=filter_low,
            filter_high_hz=filter_high,
            output_low_hz=float(output_low_hz),
            output_high_hz=float(output_high_hz),
            quality_policy=quality_policy,
        )
    )
    filtered_all, sfreq, names, bounded_evidence, bounded_start = (
        spectral_service._prepare_spectrum_source(
            recording,
            requested_start=requested_start,
            window_s=window_s,
            channels=list(plan.source_channels),
            filter_low_hz=filter_low,
            filter_high_hz=filter_high,
            notch_hz=notch_hz,
            execution_context=context.execution_context,
            preprocessing_scope="configured_continuous_before_slice",
            bad_channel_spec=context._bad_channel_spec,
            artifact_rejection_spec=context._artifact_rejection_spec,
            artifact_removal_spec=context._artifact_removal_spec,
            _preprocessed=None,
        )
    )
    window, actual_start, requested_names, bounded_evidence = (
        spectral_service._slice_and_validate_spectrum_window(
            recording,
            filtered_all=filtered_all,
            sfreq=sfreq,
            names=names,
            channels=list(plan.source_channels),
            filter_high_hz=filter_high,
            output_high_hz=out_high,
            notch_hz=notch_hz,
            requested_start=requested_start,
            requested_end=requested_end,
            window_s=window_s,
            bounded=False,
            bounded_start_sample=bounded_start,
            bounded_evidence=bounded_evidence,
        )
    )
    roi_window = synthesize_posterior_roi_signals(window, requested_names, plan)
    spectrum = call_spectrum_estimator(
        spectral_service.spectral_gateway,
        roi_window,
        sfreq,
        quality_policy=quality_policy,
        include_welch_segments=False,
        low_hz=min(filter_low, out_low, 1.0),
        high_hz=max(filter_high, out_high, 30.0),
    )
    if spectrum.gate_failed:
        raise SpectralQualityGateError(
            {
                "clean_segments": spectrum.clean_epochs,
                "total_segments": spectrum.total_epochs,
                "clean_ratio": spectrum.signal_quality,
                "gate_failed": spectrum.gate_failed,
                "rejected_reasons": list(spectrum.rejected_reasons),
                "evidence": {
                    **spectrum.evidence,
                    "preprocessing": bounded_evidence,
                    "posterior_roi": plan.to_evidence(),
                },
            }
        )
    mask = (spectrum.freqs >= out_low) & (spectrum.freqs <= out_high)
    freqs = np.asarray(spectrum.freqs[mask], dtype=float)
    psd = np.asarray(spectrum.psd[:, mask], dtype=float)
    evidence: dict[str, Any] = {
        "sfreq_hz": float(sfreq),
        "channels": list(plan.roi_channels),
        "source_channels": list(plan.source_channels),
        "posterior_roi": plan.to_evidence(),
        "preprocessing": bounded_evidence,
        "welch_contract": {
            key: ANALYSIS_CONTRACT[key]
            for key in (
                "welch_segment_s",
                "welch_segment_overlap",
                "welch_step_s",
                "welch_window",
                "welch_scaling",
            )
        },
        "filter_contract": {
            "bandpass_hz": [filter_low, filter_high],
            "preprocessing_phase": "zero_phase",
            "notch_hz": notch_hz,
            "preprocessing_scope": "configured_continuous_before_slice",
        },
        "units": {"psd": "V^2/Hz"},
        "quality": {
            "policy": quality_policy,
            "by_channel": dict(zip(plan.roi_channels, spectrum.evidence.get("channel_quality", []))),
            "clean_segments": spectrum.clean_epochs,
            "total_segments": spectrum.total_epochs,
            "clean_ratio": spectrum.signal_quality,
            "gate_failed": spectrum.gate_failed,
            "rejected_reasons": list(spectrum.rejected_reasons),
        },
    }
    return (
        SpectralEstimate(
            freqs=freqs,
            psd=psd,
            signal_quality=float(spectrum.signal_quality),
            clean_epochs=int(spectrum.clean_epochs),
            total_epochs=int(spectrum.total_epochs),
            gate_failed=None,
            rejected_reasons=tuple(spectrum.rejected_reasons),
            evidence=evidence,
        ),
        plan,
    )
