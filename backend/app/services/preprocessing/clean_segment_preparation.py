"""QC-before-filtering preparation for analyses requiring strict gap isolation."""

from app.scientific.artifact_segments import apply_artifact_rejection_mask, detect_artifact_segments
from app.scientific.primitives import detrend_and_filter_for_inspection, filter_clean_segments
import numpy as np


def prepare_clean_segments(source, target, sfreq, names, artifact_spec, *, low_hz, high_hz,
                           notch_hz, notch_q, valid_channel_names, check_cancelled,
                           allocate=np.empty, release=lambda array: None):
    """Mask exclusions on the unfiltered projected source, then filter each finite run."""
    report = None
    if artifact_spec is not None and artifact_spec.is_active:
        from dataclasses import replace

        check_cancelled()
        if artifact_spec.policy == "reject" and artifact_spec.manual_segments:
            # A rejected impulse must not influence the automatic detector either.
            manual = detect_artifact_segments(source, sfreq, names,
                replace(artifact_spec, peak_to_peak_uv=None, muscle_zscore_threshold=None),
                valid_channel_names=valid_channel_names)
            apply_artifact_rejection_mask(source, manual.segments, names, in_place=True)
        amplitude_values = None
        if artifact_spec.peak_to_peak_uv is not None:
            wide_high_hz = min(45.0, (sfreq / 2.0) - 1.5)
            if wide_high_hz > max(low_hz, 0.5):
                amplitude_values, _ = detrend_and_filter_for_inspection(
                    source, sfreq, low_hz=min(low_hz, 0.5), high_hz=wide_high_hz,
                    notch_hz=notch_hz, notch_q=notch_q,
                )
        report = detect_artifact_segments(
            source, sfreq, names, artifact_spec,
            amplitude_values_v=amplitude_values,
            muscle_values_v=source,
            valid_channel_names=valid_channel_names,
        )
        if artifact_spec.policy == "reject":
            apply_artifact_rejection_mask(source, report.segments, names, in_place=True)
    check_cancelled()
    filter_clean_segments(source, target, sfreq, low_hz=low_hz, high_hz=high_hz,
                          notch_hz=notch_hz, notch_q=notch_q, check_cancelled=check_cancelled,
                          allocate=allocate, release=release)
    return report
