"""Service orchestrating raw-vs-processed EEG Signal Quality Assessment Center."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from app.scientific.electrodes.common_reference import common_spatial_sites
from app.services.recordings.electrode_locations import resolve_electrode_labels
from app.services.analysis.quality_export import build_quality_exports
from app.core.provenance import implementation_version
from app.core.recording_time import analysis_samples
from app.models.signal_quality import (
    SignalQualityAssessRequest,
    SignalQualityAssessResponse,
    SignalQualityChannelSummaryDto,
    SignalQualityWindowCellDto,
)
from app.scientific.contracts.preprocessing import OfflinePreprocessingSpec, ScientificFilterSpec
from app.scientific.primitives import (
    bridge_evidence,
    compute_union_mask,
    quality_correlation,
    quality_preview,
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


@dataclass(frozen=True)
class _QualityWindow:
    sfreq: float
    start: int
    end: int
    requested_end_s: float
    names: list[str]
    excluded: list[str]
    values_v: np.ndarray
    eog_name: str | None
    eog_v: np.ndarray | None


def _rejections(intervals, channel, start, end):
    rejected = []
    for segment in intervals:
        names = {str(c).strip().casefold() for c in (getattr(segment, "channels", ()) or ())}
        if names and channel not in names:
            continue
        left = max(0, int(segment.start_sample) - start)
        right = min(end - start, int(segment.end_sample) - start)
        if right > left:
            rejected.append((left, right))
    return rejected


def _masked_bridge_input(vector, rejected):
    if vector is None or not rejected:
        return vector
    return np.where(compute_union_mask(len(vector), rejected), np.nan, vector)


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
        eog_names = {r.name.casefold() for r in roles if r.identity.primary_type == "dedicated_eog"}
        scientific = {n.casefold() for n in scientific_channel_names(self._recordings, target)}

        raw = self._read_window(target, request, scientific, eog_names, check_cancelled)
        sfreq, start_sample, end_sample = raw.sfreq, raw.start, raw.end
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
        check_cancelled()
        channels, preview, reference, joint_n = self._evaluate_channels(
            raw, request, prepared, bad_spec, art_spec, provenance_info, role_by_fold, check_cancelled)
        check_cancelled()
        return self._build_response(
            recording_id, request, request_id, rec, target, raw, prepared, provenance_info,
            channels, preview, reference, joint_n, check_cancelled)

    def _read_window(self, target, request, scientific, eog_names, check_cancelled):
        # 1. Read un-notched, unfiltered montage/raw signal for true raw acquisition quality.
        with self._recordings.open_access_session(target) as session:
            check_cancelled()
            sfreq = float(session.sampling_rate_hz)
            total_samples = int(session.sample_count)
            req_end_s = request.end_s if request.end_s is not None else float(total_samples / sfreq)
            try:
                start_sample, end_sample = analysis_samples(
                    request.start_s, sfreq, total_samples, end_s=req_end_s,
                )
            except ValueError as exc:
                raise ValueError("质量评估时间区间超出录音有效范围。") from exc
            if end_sample <= start_sample:
                raise ValueError("质量评估时间区间超出录音有效范围。")
            raw_names = [n for n in session.channel_names if n.casefold() in scientific]
            if not raw_names:
                raise ValueError("没有匹配的有效 EEG 通道，无法评估信号质量。")
            excluded_non_cortical = [n for n in session.channel_names if n not in raw_names]
            if request.preview_channel is not None:
                if request.preview_channel not in raw_names or end_sample - start_sample > min(30 * sfreq, 120000):
                    raise ValueError("复核通道不存在或选窗超过 30 秒 / 120000 样本。")
            raw_block = session.read_samples(start_sample, end_sample, raw_names, check_cancelled=check_cancelled)
            raw_matrix = np.asarray(raw_block.values_v, dtype=np.float64)

        check_cancelled()
        # The scientific EEG reader deliberately isolates auxiliary channels before reference projection.
        eog_data = eog_name = None
        if eog_names:
            with self._recordings.open_access_session(target, raw_voltage_channels=True) as aux:
                if (aux.sampling_rate_hz != sfreq or aux.sample_count != total_samples
                        or aux.identity.source_sha256 != raw_block.source_identity.source_sha256):
                    raise ValueError("眼电与 EEG 的数据来源或采样时钟不一致。")
                eog_name = next((n for n in aux.channel_names if n.casefold() in eog_names), None)
                if eog_name:
                    eog_data = aux.read_samples(start_sample, end_sample, [eog_name], check_cancelled=check_cancelled).values_v[:, 0]
                    excluded_non_cortical.extend(n for n in aux.channel_names if n.casefold() in eog_names and n not in excluded_non_cortical)
        return _QualityWindow(sfreq, start_sample, end_sample, req_end_s, raw_names,
                              excluded_non_cortical, raw_matrix, eog_name, eog_data)

    @staticmethod
    def _evaluate_channels(raw, request, prepared, bad_spec, art_spec, provenance_info, role_by_fold, check_cancelled):
        sfreq, start_sample, end_sample = raw.sfreq, raw.start, raw.end
        raw_names, raw_matrix = raw.names, raw.values_v
        eog_data, eog_name = raw.eog_v, raw.eog_name
        has_dedicated_eog = eog_data is not None
        proc_by_fold = {name.casefold(): idx for idx, name in enumerate(prepared.channel_names)}
        bad_norm = bad_spec.normalized()
        bad_fold = {c.casefold() for c in bad_norm.channels}
        formulas = {str(f["name"]).casefold(): f for f in (provenance_info.get("formulas") or ())
                    if isinstance(f, dict) and f.get("name")}
        reject_active = art_spec.normalized().policy == "reject"
        intervals = getattr(prepared, "artifact_intervals", ()) or ()
        rejected = {n.casefold(): _rejections(intervals, n.casefold(), start_sample, end_sample)
                    for n in raw_names} if reject_active else {}

        sites = common_spatial_sites(provenance_info.get("formulas") or [], allow_pair=True)
        labels = [sites.get(n.casefold(), "" if formulas else
                            n[:-4] if n.casefold().endswith(("-avg", "-ref")) else n) for n in raw_names]
        try:
            locations = resolve_electrode_labels(labels)
        except (RuntimeError, ValueError, KeyError):
            locations = [dict(canonical_site=None, coordinates=None, map_coordinates=None) for _ in labels]
        reference = "原始记录" if not formulas else "导联投影"
        if sites:
            first = next(iter(formulas.values()))
            kind = first["negative_kind"].casefold()
            reference = {"originalhardwarereference": "REF", "mean": "AVG"}.get(
                kind, "参考 " + "+".join(first.get("negative_labels", ())))
        preview = None
        bridging_map = detect_suspected_bridging(raw_matrix, raw_names)
        channel_dtos: list[SignalQualityChannelSummaryDto] = []

        bridge_cache = {}
        joint_usable = np.ones(end_sample - start_sample, dtype=bool)
        retained = 0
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

            ch_rej = rejected.get(ch_fold, ())
            if proc_vec is not None:
                retained += 1
                joint_usable &= np.isfinite(proc_vec)
                for s, e in ch_rej:
                    joint_usable[s:e] = False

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
            location = locations[col_idx]
            eog = summary["suspected_eog"]
            if eog_data is not None:
                eog["reference_channel"] = eog_name
                valid = np.isfinite(eog_data) & np.isfinite(raw_matrix[:, col_idx])
                eog["reference_r"] = quality_correlation(raw_matrix[valid, col_idx], eog_data[valid])
            bridge = bridging_map[ch_name]
            if bridge.get("partner"):
                partner = raw_names.index(bridge["partner"])
                other = proc_by_fold.get(bridge["partner"].casefold())
                pair = tuple(sorted((col_idx, partner)))
                if pair not in bridge_cache:
                    bridge_cache[pair] = bridge_evidence(
                        raw_matrix[:, col_idx], raw_matrix[:, partner],
                        _masked_bridge_input(proc_vec, ch_rej),
                        _masked_bridge_input(None if other is None else prepared.data[start_sample:end_sample, other],
                                             rejected.get(bridge["partner"].casefold(), ())),
                        round(request.window_s * sfreq), round(request.step_s * sfreq),
                        location["coordinates"], locations[partner]["coordinates"])
                bridge.update(bridge_cache[pair])
            if ch_name == request.preview_channel:
                preview = quality_preview(ch_name, raw_matrix[:, col_idx], proc_vec, sfreq,
                                          compute_union_mask(end_sample - start_sample, ch_rej))
            channel_dtos.append(SignalQualityChannelSummaryDto(
                channel=ch_name, site=location['canonical_site'], map_coordinates=location['map_coordinates'],
                role=role_by_fold.get(ch_fold, "eeg"),
                is_excluded_after_preprocessing=(proc_col is None),
                suspected_bridging=bridging_map.get(ch_name, {}),
                windows=[SignalQualityWindowCellDto(**c) for c in cells],
                **summary,
            ))

        return channel_dtos, preview, reference, int(joint_usable.sum()) if retained else 0

    @staticmethod
    def _build_response(recording_id, request, request_id, rec, target, raw, prepared, provenance_info,
                        channel_dtos, preview, reference, joint_n, check_cancelled):
        sfreq, start_sample, end_sample = raw.sfreq, raw.start, raw.end
        raw_names, excluded_non_cortical = raw.names, raw.excluded
        req_end_s, has_dedicated_eog = raw.requested_end_s, raw.eog_v is not None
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
            selected_reference=str(provenance_info.get("analysis_reference") or reference),
            effective_reference=str(provenance_info.get("analysis_reference") or reference),
            preprocessing_identity=source_id,
            low_hz=float(request.low_hz),
            high_hz=float(request.high_hz),
            unit="mixed_quality_metrics",
            quality_status="valid" if joint_n == end_sample - start_sample else "partial" if joint_n else "unavailable",
            effective_sample_count=joint_n,
            effective_clean_duration_s=joint_n / sfreq,
            extra={"duration_scope": "intersection_of_retained_channels"},
            sample_start=start_sample,
            sample_end=end_sample,
            request_id=request_id,
        )
        csv_content, evidence_json, export_sha = build_quality_exports(
            rec_key, sfreq, start_sample, end_sample, request, channel_dtos, eff_ev, check_cancelled, _INTERPRETATION_NOTICE, reference,
        )
        return SignalQualityAssessResponse(
            reference=reference, preview=preview, has_dedicated_eog=has_dedicated_eog,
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
