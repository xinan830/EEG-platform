"""Service orchestrating raw-vs-processed EEG Signal Quality Assessment Center."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from typing import Any, Callable

import numpy as np

from app.core.provenance import implementation_version
from app.core.recording_time import floor_sample
from app.models.signal_quality import (
    SignalQualityAssessRequest,
    SignalQualityAssessResponse,
    SignalQualityChannelSummaryDto,
    SignalQualityWindowCellDto,
)
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.scientific.primitives import (
    SIGNAL_QUALITY_ALGORITHM_VERSION,
    SIGNAL_QUALITY_METRIC_DICTIONARY,
    THRESHOLD_VERSION,
    detect_suspected_bridging,
    evaluate_channel_quality,
)
from app.services.analysis.envelope_execution import EnvelopeAnalysisExecutionControl
from app.services.analysis.effective_evidence import build_effective_evidence_v1
from app.services.recordings.recording_channel_roles import resolve_recording_roles, scientific_channel_names

_INTERPRETATION_NOTICE = (
    "原始采集质量指标始终基于未陷波、未带通的原始/导联投影信号计算；"
    "50 Hz 陷波、坏段剔除或通道插值仅代表后续分析处理影响，不代表原始采集质量提高。"
    "肌电/眼电/桥接均为未校准疑似提示，不生成综合好坏分，也不自动剔除。"
)


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return repr(v)
    return str(v)


class SignalQualityService:
    """Computes raw vs processed per-channel and per-window EEG quality metrics & exports."""

    def __init__(self, recordings: Any, offline_preprocessing: Any) -> None:
        self._recordings = recordings
        self._prep = offline_preprocessing

    @staticmethod
    def get_metric_dictionary() -> list[dict[str, Any]]:
        return [dict(item) for item in SIGNAL_QUALITY_METRIC_DICTIONARY]

    def assess(
        self,
        recording_id: str,
        request: SignalQualityAssessRequest,
        *,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> SignalQualityAssessResponse:
        check_cancelled()
        rec = self._recordings.require_recording(recording_id)
        target = self._recordings.select_analysis_montage(rec, request.montage_id) if request.montage_id else rec
        provenance_info = self._recordings.analysis_signal_provenance(target)
        storage_dir = getattr(self._recordings, "storage_dir", None)
        roles = (
            resolve_recording_roles(storage_dir, target)
            if (storage_dir is not None and hasattr(target, "extension"))
            else ()
        )
        role_by_fold = {r.name.casefold(): r.identity.primary_type for r in roles}
        has_dedicated_eog = any(r.identity.primary_type == "dedicated_eog" for r in roles)
        scientific = {n.casefold() for n in scientific_channel_names(self._recordings, target)}

        # 1. Read un-notched, unfiltered montage/raw signal for true raw acquisition quality.
        with self._recordings.open_access_session(target) as session:
            check_cancelled()
            sfreq = float(session.sampling_rate_hz)
            total_samples = int(session.sample_count)
            start_sample = floor_sample(request.start_s, sfreq)
            req_end_s = request.end_s if request.end_s is not None else float(total_samples / sfreq)
            end_sample = total_samples if request.end_s is None else floor_sample(req_end_s, sfreq)
            if start_sample >= total_samples or end_sample <= start_sample or end_sample > total_samples:
                raise ValueError("质量评估时间区间超出录音有效范围。")
            raw_names = [n for n in session.channel_names if n.casefold() in scientific]
            if not raw_names:
                raise ValueError("没有匹配的有效 EEG 通道，无法评估信号质量。")
            excluded_non_cortical = [n for n in session.channel_names if n not in raw_names]
            raw_block = session.read_samples(start_sample, end_sample, raw_names, check_cancelled=check_cancelled)
            raw_matrix = np.asarray(raw_block.values_v, dtype=np.float64)

        check_cancelled()
        # 2. Prepare processed comparison stream (strict contiguous_clean_segments isolation).
        bad_spec, art_spec, rem_spec = request.preprocessing.to_specs()
        prep_spec = OfflinePreprocessingSpec(
            ScientificFilterSpec(request.low_hz, request.high_hz, request.notch_hz, scope="contiguous_clean_segments"),
            bad_spec, art_spec, rem_spec,
        )
        prepared = self._prep.prepare_continuous(
            target, low_hz=request.low_hz, high_hz=request.high_hz, notch_hz=request.notch_hz,
            preprocessing_spec=prep_spec, execution_context=EnvelopeAnalysisExecutionControl(check_cancelled, request_id),
        )
        check_cancelled()

        if not np.isclose(prepared.sfreq, sfreq, rtol=0, atol=1e-8) or len(prepared.data) < end_sample:
            raise ValueError("质量评估前后采样时钟或样本范围不一致")
        proc_by_fold = {name.casefold(): idx for idx, name in enumerate(prepared.channel_names)}
        bad_norm = bad_spec.normalized()
        bad_fold = {c.casefold() for c in bad_norm.channels}
        formulas = {str(f["name"]).casefold(): f for f in (provenance_info.get("formulas") or ())
                    if isinstance(f, dict) and f.get("name")}
        reject_active = art_spec.normalized().policy == "reject"
        intervals = getattr(prepared, "artifact_intervals", ()) or ()

        bridging_map = detect_suspected_bridging(raw_matrix, raw_names)
        channel_dtos: list[SignalQualityChannelSummaryDto] = []

        for col_idx, ch_name in enumerate(raw_names):
            check_cancelled()
            ch_fold = ch_name.casefold()
            proc_col = proc_by_fold.get(ch_fold)
            proc_vec = (
                np.asarray(prepared.data[start_sample:end_sample, proc_col], dtype=np.float64)
                if proc_col is not None
                else None
            )
            f_entry = formulas.get(ch_fold)
            f_inputs = [f_entry["positive"], *f_entry.get("negative_labels", ())] if f_entry else [ch_name]
            is_interp = bool(bad_norm.is_active and bad_norm.policy == "interpolate"
                             and any(str(lbl).casefold() in bad_fold for lbl in f_inputs))

            ch_rej: list[tuple[int, int]] = []
            if reject_active:
                for seg in intervals:
                    seg_chs = {str(c).strip().casefold() for c in (getattr(seg, "channels", ()) or ())}
                    if seg_chs and ch_fold not in seg_chs:
                        continue
                    s = max(0, int(seg.start_sample) - start_sample)
                    e = min(end_sample - start_sample, int(seg.end_sample) - start_sample)
                    if e > s:
                        ch_rej.append((s, e))

            summary, cells = evaluate_channel_quality(
                raw_matrix[:, col_idx], proc_vec, sfreq,
                start_sample=start_sample,
                rejected_intervals_rel=ch_rej,
                is_interpolated=is_interp,
                processed_lowpass_hz=request.high_hz,
                has_dedicated_eog=has_dedicated_eog,
                window_s=request.window_s,
                step_s=request.step_s,
                check_cancelled=check_cancelled,
            )
            channel_dtos.append(SignalQualityChannelSummaryDto(
                channel=ch_name,
                role=role_by_fold.get(ch_fold, "eeg"),
                is_excluded_after_preprocessing=(proc_col is None),
                suspected_bridging=bridging_map.get(ch_name, {}),
                windows=[SignalQualityWindowCellDto(**c) for c in cells],
                **summary,
            ))

        rec_key = f"rec_{hashlib.sha256(str(getattr(rec, 'source_sha256', recording_id)).encode('utf-8')).hexdigest()[:12]}"
        source_id = str(getattr(getattr(prepared, "contract", None), "identity", None) or getattr(prepared, "source_identity", "") or "")
        eff_ev = build_effective_evidence_v1(
            analysis_request=request,
            recording_id=recording_id,
            source_sha256=getattr(target, "source_sha256", None),
            algorithm_id="signal_quality",
            algorithm_version=SIGNAL_QUALITY_ALGORITHM_VERSION,
            requested_start_s=float(request.start_s),
            requested_end_s=float(req_end_s),
            effective_start_s=float(start_sample / sfreq),
            effective_end_s=float(end_sample / sfreq),
            original_sfreq_hz=sfreq,
            effective_sfreq_hz=sfreq,
            effective_channels=[c.channel for c in channel_dtos if not c.is_excluded_after_preprocessing],
            excluded_channels=excluded_non_cortical + [c.channel for c in channel_dtos if c.is_excluded_after_preprocessing],
            selected_reference=str(provenance_info.get("analysis_reference") or ""),
            effective_reference=str(provenance_info.get("analysis_reference") or ""),
            preprocessing_identity=source_id,
            low_hz=float(request.low_hz),
            high_hz=float(request.high_hz),
            unit="mixed_quality_metrics",
            quality_status="valid",
            sample_start=start_sample,
            sample_end=end_sample,
            request_id=request_id,
        )
        csv_content, evidence_json, export_sha = self._build_exports(
            rec_key, sfreq, start_sample, end_sample, request, channel_dtos, eff_ev, check_cancelled,
        )
        return SignalQualityAssessResponse(
            recording_id=recording_id,
            recording_key=rec_key,
            algorithm_version=SIGNAL_QUALITY_ALGORITHM_VERSION,
            threshold_version=THRESHOLD_VERSION,
            sfreq_hz=sfreq,
            requested_start_s=float(request.start_s),
            requested_end_s=float(req_end_s),
            effective_start_s=float(start_sample / sfreq),
            effective_end_s=float(end_sample / sfreq),
            start_sample=start_sample,
            end_sample=end_sample,
            window_s=float(request.window_s),
            step_s=float(request.step_s),
            channel_names=raw_names,
            excluded_non_cortical_channels=excluded_non_cortical,
            channels=channel_dtos,
            interpretation_notice=_INTERPRETATION_NOTICE,
            provenance={
                "recording_key": rec_key,
                "request_id": request_id,
                "implementation_version": implementation_version(),
                "threshold_version": THRESHOLD_VERSION,
                "effective_evidence": eff_ev,
                "input_digest": eff_ev["input_digest"],
                "filter": {"low_hz": request.low_hz, "high_hz": request.high_hz, "notch_hz": request.notch_hz},
                "preprocessing": request.preprocessing.model_dump(mode="json"),
            },
            csv_content=csv_content,
            evidence_json=evidence_json,
            export_sha256=export_sha,
        )

    @staticmethod
    def _build_exports(
        rec_key: str, sfreq: float, start_sample: int, end_sample: int,
        request: SignalQualityAssessRequest, channels: list[SignalQualityChannelSummaryDto],
        eff_ev: dict[str, Any], check_cancelled: Callable[[], None],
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
                ("raw_available_duration_s", ch.raw_available_duration_s, "s", ""),
                ("rejected_duration_s", ch.rejected_duration_s, "s", ""),
                ("interpolated_duration_s", ch.interpolated_duration_s, "s", ""),
                ("effective_duration_s", ch.effective_duration_s, "s", ""),
                ("effective_coverage_ratio", ch.effective_coverage_ratio, "ratio", ""),
                ("raw_coverage_ratio", ch.raw_coverage_ratio, "ratio", ""),
                ("missing_ratio", ch.missing_ratio, "ratio", ""),
                ("flatline_ratio", ch.flatline_ratio, "ratio", ""),
                ("raw_max_ptp_uv", ch.raw_max_ptp_uv, "uV", ""),
                ("processed_max_ptp_uv", ch.processed_max_ptp_uv, "uV", ""),
                ("raw_line_noise_50hz_db", ch.raw_line_noise_db, "dB", ch.raw_line_noise_reason or ""),
                ("processed_line_noise_50hz_db", ch.processed_line_noise_db, "dB", ch.processed_line_noise_reason or ""),
                ("common_valid_samples", ch.common_valid_samples, "samples", ""),
            ):
                writer.writerow([rec_key, ch.channel, -1, round(start_sample / sfreq, 6), round(end_sample / sfreq, 6),
                                 "channel_summary", metric, _fmt(val), unit, reason, THRESHOLD_VERSION])
            for metric, hint, key in (("suspected_emg", ch.suspected_emg, "value"),
                                      ("suspected_eog", ch.suspected_eog, "value"),
                                      ("suspected_bridging", ch.suspected_bridging, "max_r")):
                reason = ";".join(filter(None, (hint.get("unavailable_reason"), hint.get("note"),
                                                "flagged" if hint.get("flagged") else None)))
                writer.writerow([rec_key, ch.channel, -1, start_sample / sfreq, end_sample / sfreq,
                                 "channel_summary", metric, _fmt(hint.get(key)),
                                 "abs_r" if key == "max_r" else "ratio", reason, THRESHOLD_VERSION])
            for w in ch.windows:
                writer.writerow([rec_key, ch.channel, w.window_index, w.start_s, w.end_s, "window",
                                 "coverage_ratio", _fmt(w.coverage_ratio), "ratio", ";".join(w.flags), THRESHOLD_VERSION])
                writer.writerow([rec_key, ch.channel, w.window_index, w.start_s, w.end_s, "window",
                                 "raw_ptp_uv", _fmt(w.raw_ptp_uv), "uV", ";".join(w.flags), THRESHOLD_VERSION])
                writer.writerow([rec_key, ch.channel, w.window_index, w.start_s, w.end_s, "window",
                                 "raw_line_noise_50hz_db", _fmt(w.raw_line_noise_db), "dB",
                                 w.raw_line_noise_reason or ";".join(w.flags), THRESHOLD_VERSION])
        csv_content = buf.getvalue()
        # Keep private registration identifiers in the live response, never in the portable sidecar.
        private = {"recording_id", "source_sha256", "request_id", "montage_id", "preprocessing_identity"}
        public_ev = {k: v for k, v in eff_ev.items() if k not in private}
        evidence = {
            "schema_version": SIGNAL_QUALITY_ALGORITHM_VERSION,
            "notch_hz": request.notch_hz,
            "window_s": request.window_s,
            "step_s": request.step_s,
            "recording_key": rec_key,
            "threshold_version": THRESHOLD_VERSION,
            "interpretation_notice": _INTERPRETATION_NOTICE,
            "effective_evidence": public_ev,
            "csv_sha256": hashlib.sha256(csv_content.encode("utf-8")).hexdigest(),
            "channel_count": len(channels),
        }
        evidence_json = json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True)
        export_sha = hashlib.sha256((csv_content + evidence_json).encode("utf-8")).hexdigest()
        return csv_content, evidence_json, export_sha
