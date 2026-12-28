"""Portable quality evidence; never serialize waveform previews or private paths."""
import csv
import hashlib
import io
import json
from typing import Any, Callable

from app.models.signal_quality import SignalQualityAssessRequest, SignalQualityChannelSummaryDto
from app.scientific.primitives import SIGNAL_QUALITY_ALGORITHM_VERSION, THRESHOLD_VERSION


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return repr(v)
    return str(v)


def build_quality_exports(
    rec_key: str, sfreq: float, start_sample: int, end_sample: int,
    request: SignalQualityAssessRequest, channels: list[SignalQualityChannelSummaryDto],
    eff_ev: dict[str, Any], check_cancelled: Callable[[], None],
    notice: str, reference: str,
) -> tuple[str, str, str]:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([
        "recording_key", "channel", "window_index", "start_s", "end_s", "scope",
        "metric", "value", "unit", "reason", "threshold_version",
    ])
    for ch in channels:
        check_cancelled()
        for metric, val, unit, reason in (
            ("is_interpolated", ch.is_interpolated, "bool", ""),
            ("is_excluded", ch.is_excluded_after_preprocessing, "bool", ""),
            ("raw_available_duration_s", ch.raw_available_duration_s, "s", ""),
            ("rejected_duration_s", ch.rejected_duration_s, "s", ""),
            ("interpolated_duration_s", ch.interpolated_duration_s, "s", ""),
            ("effective_duration_s", ch.effective_duration_s, "s", ""),
            ("effective_coverage_ratio", ch.effective_coverage_ratio, "ratio", ""),
            ("raw_coverage_ratio", ch.raw_coverage_ratio, "ratio", ""),
            ("processed_missing_ratio", ch.processed_missing_ratio, "ratio", ""),
            ("rejected_ratio", ch.rejected_ratio, "ratio", ""),
            ("eog_reference_r", ch.suspected_eog.reference_r, "r", ch.suspected_eog.reference_channel or "NO_DEDICATED_EOG"),
            ("missing_ratio", ch.missing_ratio, "ratio", ""),
            ("flatline_ratio", ch.flatline_ratio, "ratio", ""),
            ("raw_max_ptp_uv", ch.raw_max_ptp_uv, "uV", ""),
            ("processed_max_ptp_uv", ch.processed_max_ptp_uv, "uV", ""),
            ("raw_line_noise_50hz_db", ch.raw_line_noise_db, "dB", ch.raw_line_noise_reason or ""),
            ("processed_line_noise_50hz_db", ch.processed_line_noise_db, "dB", ch.processed_line_noise_reason or ""),
            ("raw_rms_uv", ch.raw_rms_uv, "uV", ""),
            ("processed_rms_uv", ch.processed_rms_uv, "uV", ""),
            ("rms_delta_uv", ch.rms_delta_uv, "uV", ""),
            ("line_noise_delta_db", ch.line_noise_delta_db, "dB", ch.processed_line_noise_reason or ch.raw_line_noise_reason or ""),
            ("raw_common_line_noise_db", ch.raw_common_line_noise_db, "dB", ""),
            ("processed_flatline_ratio", ch.processed_flatline_ratio, "ratio", ""),
            ("common_valid_samples", ch.common_valid_samples, "samples", ""),
        ):
            if val is None and not reason:
                reason = "NO_PROCESSED_COMPARISON" if ch.is_excluded_after_preprocessing else "INSUFFICIENT_SAMPLES"
            writer.writerow([rec_key, ch.channel, -1, round(start_sample / sfreq, 6), round(end_sample / sfreq, 6),
                             "channel_summary", metric, _fmt(val), unit, reason, THRESHOLD_VERSION])
        for metric, hint, key in (("suspected_emg", ch.suspected_emg, "value"),
                                  ("suspected_eog", ch.suspected_eog, "value"),
                                  ("suspected_bridging", ch.suspected_bridging, "max_r")):
            reason = ";".join(filter(None, (hint.unavailable_reason, hint.note,
                                            "flagged" if hint.flagged else None)))
            writer.writerow([rec_key, ch.channel, -1, start_sample / sfreq, end_sample / sfreq,
                             "channel_summary", metric, _fmt(getattr(hint, key)),
                             "abs_r" if key == "max_r" else "ratio", reason, THRESHOLD_VERSION])
        for key, unit in (("partner", "channel"), ("common_raw_r", "r"), ("processed_r", "r"),
                          ("template_distance_mm", "mm"), ("persistent_ratio", "ratio"), ("difference_std_uv", "uV")):
            if getattr(ch.suspected_bridging, key) is not None:
                writer.writerow([rec_key, ch.channel, -1, start_sample / sfreq, end_sample / sfreq,
                                 "channel_summary", "bridge_" + key, _fmt(getattr(ch.suspected_bridging, key)), unit, "", THRESHOLD_VERSION])
        for w in ch.windows:
            if w.window_index % 128 == 0:
                check_cancelled()
            for key, unit in (("coverage_delta_pp", "percentage_points"), ("processed_line_noise_db", "dB"), ("line_noise_delta_db", "dB"),
                              ("raw_rms_uv", "uV"), ("processed_rms_uv", "uV"), ("rms_delta_uv", "uV"),
                              ("processed_ptp_uv", "uV"), ("ptp_delta_uv", "uV"), ("rejected_ratio", "ratio"),
                              ("missing_ratio", "ratio"), ("processed_missing_ratio", "ratio"),
                              ("flatline", "bool"), ("processed_flatline", "bool"),
                              ("common_valid_samples", "samples"), ("raw_valid_samples", "samples"),
                              ("processed_valid_samples", "samples")):
                value = getattr(w, key)
                reason = (w.processed_line_noise_reason or w.raw_line_noise_reason) if unit == "dB" else w.comparison_reason
                writer.writerow([rec_key, ch.channel, w.window_index, w.start_s, w.end_s, "window",
                                 key, _fmt(value), unit, (reason or "INSUFFICIENT_SAMPLES") if value is None else "", THRESHOLD_VERSION])
            writer.writerow([rec_key, ch.channel, w.window_index, w.start_s, w.end_s, "window",
                             "coverage_ratio", _fmt(w.coverage_ratio), "ratio", ";".join(w.flags), THRESHOLD_VERSION])
            writer.writerow([rec_key, ch.channel, w.window_index, w.start_s, w.end_s, "window",
                             "raw_ptp_uv", _fmt(w.raw_ptp_uv), "uV", "" if w.raw_ptp_uv is not None else "INSUFFICIENT_SAMPLES", THRESHOLD_VERSION])
            writer.writerow([rec_key, ch.channel, w.window_index, w.start_s, w.end_s, "window",
                             "raw_line_noise_50hz_db", _fmt(w.raw_line_noise_db), "dB",
                             w.raw_line_noise_reason or "", THRESHOLD_VERSION])
    csv_content = buf.getvalue()
    # Keep private registration identifiers in the live response, never in the portable sidecar.
    private = {"recording_id", "source_sha256", "request_id", "montage_id", "preprocessing_identity"}
    public_ev = {k: v for k, v in eff_ev.items() if k not in private}
    evidence = {
        "schema_version": SIGNAL_QUALITY_ALGORITHM_VERSION,
        "notch_hz": request.notch_hz, "low_hz": request.low_hz, "high_hz": request.high_hz,
        "reference": reference,
        "bad_channel_policy": request.preprocessing.bad_channels.policy,
        "rejection_policy": request.preprocessing.artifact_rejection.policy,
        "removal_method": request.preprocessing.artifact_removal.method,
        "window_s": request.window_s,
        "step_s": request.step_s,
        "recording_key": rec_key,
        "threshold_version": THRESHOLD_VERSION,
        "interpretation_notice": notice,
        "effective_evidence": public_ev,
        "csv_sha256": hashlib.sha256(csv_content.encode("utf-8")).hexdigest(),
        "channel_count": len(channels),
    }
    evidence_json = json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True)
    export_sha = hashlib.sha256((csv_content + evidence_json).encode("utf-8")).hexdigest()
    return csv_content, evidence_json, export_sha
