"""Server-verified A/B EEG comparison service (preview & compute)."""

from __future__ import annotations

from contextlib import nullcontext
import hashlib
import json
from typing import Any, Callable
from uuid import uuid4

from .comparison_errors import ComparisonDomainError
import numpy as np

from app.models.comparison import (
    COMPARISON_RULE_VERSION,
    ComparisonComputeRequest,
    ComparisonComputeResponse,
    ComparisonMetricResultDto,
    ComparisonPreviewRequest,
    ComparisonPreviewResponse,
    ComparisonSideRequest,
    ComparisonSideSummaryDto,
)
from app.core.provenance import implementation_version
from app.core.recording_time import exceeds_duration
from app.scientific.contracts import SampleRange
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import SourceLocalizationUnavailableError
from .envelope_execution import EnvelopeAnalysisExecutionControl
from .comparison_inputs import metric_request, metric_reasons, resolve_comparison_channels, selected_network, spectral_side, welch
from app.persistence.repositories.project import ProjectRepository
from app.scientific.primitives import (
    align_canonical_channels,
    compare_connectivity_matrices,
    compare_psd_arrays,
    compare_rbp_arrays,
    compare_source_localization_results,
    compare_specparam_results,
)
from app.services.analysis.comparison_export import build_comparison_exports


def _anon_key(raw: str | None, prefix: str) -> str | None:
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]}" if raw else None


class ComparisonService:
    """Validates comparability, executes A/B science on backend, and computes B - A."""

    def __init__(
        self,
        recordings: Any,
        offline_preprocessing: Any,
        specparam_service: Any,
        connectivity_service: Any,
        source_localization_service: Any,
        *, compute_coordinator: Any = None,
    ) -> None:
        self._recordings = recordings
        self._prep = offline_preprocessing
        self._specparam = specparam_service
        self._connectivity = connectivity_service
        self._source_loc = source_localization_service
        self._coordinator = compute_coordinator

    def metric_lease(self, metric, check, *, lane="interactive"):
        # Source localization already yields its own slot between solver chunks.
        if metric == "source_localization" or self._coordinator is None:
            return nullcontext()
        return self._coordinator.acquire(lane, check)

    def preview(self, request: ComparisonPreviewRequest, *, request_id: str | None = None) -> ComparisonPreviewResponse:
        return self._evaluate(request, execute=False, request_id=request_id)  # type: ignore[return-value]

    def compute(
        self,
        request: ComparisonComputeRequest,
        *,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> ComparisonComputeResponse:
        return self._evaluate(request, execute=True, request_id=request_id, check_cancelled=check_cancelled)  # type: ignore[return-value]

    def _evaluate(
        self,
        request: ComparisonPreviewRequest,
        *,
        execute: bool,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> ComparisonPreviewResponse | ComparisonComputeResponse:
        check_cancelled()
        if request.rule_version != COMPARISON_RULE_VERSION:
            raise ComparisonDomainError(status_code=422, detail=f"不支持的对比规则版本：{request.rule_version}")

        side_a, rec_a, prep_a, proj_a, subj_a = self._resolve_side(request.side_a)
        side_b, rec_b, prep_b, proj_b, subj_b = self._resolve_side(request.side_b)
        same_recording = rec_a.id == rec_b.id
        if not same_recording:
            raise ComparisonDomainError(409, detail={"code":"PAIR_VALIDATION_PENDING","message":"跨录音尚未完成同人验收，仅开放同录音对比。"})
        subject_verification = self._verify_same_subject(
            same_recording=same_recording,
            subj_a=subj_a,
            subj_b=subj_b,
            confirmed=request.confirm_missing_subject_same_person,
        )
        overlap_notice = self._detect_overlap(same_recording, side_a, side_b)
        preview_digest = self._compute_preview_digest(request, side_a, side_b)

        if execute and isinstance(request, ComparisonComputeRequest) and request.preview_digest:
            if request.preview_digest != preview_digest:
                raise ComparisonDomainError(status_code=409, detail={"code": "COMPARISON_PREVIEW_STALE", "message": "对比输入已变化，请先刷新预检。"})

        global_reasons = self._check_global_comparability(request.side_a, request.side_b, side_a, side_b, prep_a, prep_b)
        aligned, align_status, align_reasons = align_canonical_channels(
            side_a.effective_channels, side_b.effective_channels, allow_subset=request.allow_common_channel_subset
        )

        resolved = request.model_copy(update={
            "side_a": request.side_a.model_copy(update={"channel_names":side_a.effective_channels}),
            "side_b": request.side_b.model_copy(update={"channel_names":side_b.effective_channels})})
        spectra = {}
        metrics_out: list[ComparisonMetricResultDto] = []
        for metric in request.metrics:
            check_cancelled()
            issues = global_reasons or metric_reasons(metric, resolved.side_a, resolved.side_b, align_status)
            if issues:
                metrics_out.append(ComparisonMetricResultDto(metric=metric, status="blocked", reasons=issues, unit="-"))
                continue
            if align_status == "blocked":
                metrics_out.append(ComparisonMetricResultDto(metric=metric, status="blocked", reasons=list(align_reasons), unit="-"))
                continue
            if not execute:
                status = "warning" if (align_status == "warning" or abs(side_a.duration_s - side_b.duration_s) > 1e-6) else "comparable"
                reasons = [*align_reasons]
                if abs(side_a.duration_s - side_b.duration_s) > 1e-6:
                    reasons.append(f"有效时长差异：A {side_a.duration_s:.2f} s vs B {side_b.duration_s:.2f} s")
                metrics_out.append(ComparisonMetricResultDto(metric=metric, status=status, reasons=reasons, unit=request.side_a.connectivity_metric if metric == "connectivity" else self._default_unit(metric)))
                continue

            with self.metric_lease(metric, check_cancelled):
                result = self._compute_metric(metric, resolved, aligned, spectra, check_cancelled)
            check_cancelled()
            if result.rows and not any(row.get("delta") is not None for row in result.rows) and not result.payload:
                result.status = "blocked"
                result.reasons.append("没有通过质量门的匹配单元")
            if result.status != "blocked" and (align_status == "warning" or
                    any(r.get("status") == "blocked" for r in result.rows)):
                result.status = "warning"
                result.reasons.extend(align_reasons or ["部分单元不可比"])
            metrics_out.append(result)

        comparison_id = uuid4().hex[:16]
        if not execute:
            return ComparisonPreviewResponse(
                comparison_id=comparison_id, request_id=request_id, preview_digest=preview_digest,
                same_recording=same_recording, subject_verification=subject_verification,
                overlap_notice=overlap_notice, side_a_summary=side_a, side_b_summary=side_b, metrics=metrics_out,
            )

        csv_content, sidecar_json, export_sha256 = build_comparison_exports(
            comparison_id=comparison_id, side_a=side_a, side_b=side_b, metrics=metrics_out,
            subject_verification=subject_verification, overlap_notice=overlap_notice,
        )
        return ComparisonComputeResponse(
            comparison_id=comparison_id, request_id=request_id, preview_digest=preview_digest,
            same_recording=same_recording, subject_verification=subject_verification,
            overlap_notice=overlap_notice, side_a_summary=side_a, side_b_summary=side_b,
            metrics=metrics_out, csv_content=csv_content, sidecar_json=sidecar_json, export_sha256=export_sha256,
        )

    def _compute_metric(self, metric, request, aligned, spectra, check):
        a, b = request.side_a, request.side_b
        try:
            if metric in ("psd", "rbp"):
                def spectrum(label, side):
                    side = spectral_side(side, metric)
                    key = (label,side.low_hz,side.high_hz,side.notch_hz)
                    if key not in spectra:
                        check()
                        spectra[key] = welch(self._recordings, self._prep, side, check=check)
                    return spectra[key]
                fa, pa, names_a, ea = spectrum("a",a)
                fb, pb, names_b, eb = spectrum("b",b)
                compare = compare_psd_arrays if metric == "psd" else compare_rbp_arrays
                st, rs, rows, payload = compare(fa, pa, fb, pb, aligned)
                if [ea["finite_samples"][p.index_a] for p in aligned] != [eb["finite_samples"][p.index_b] for p in aligned]:
                    if st != "blocked":
                        st = "warning"
                    rs.append("两侧有效样本数不同")
                return ComparisonMetricResultDto(metric=metric, status=st, reasons=rs, rows=rows,
                    payload=payload, unit=self._default_unit(metric), summary={"a":ea,"b":eb})

            def run(side):
                check()
                req = metric_request(metric, side)
                if metric == "specparam":
                    return self._specparam.analyze(
                        side.recording_id, req,
                        execution_context=EnvelopeAnalysisExecutionControl(check, None, None),
                    )
                if metric == "connectivity":
                    return self._connectivity.compute_window(side.recording_id, req, execution_context=EnvelopeAnalysisExecutionControl(check))
                return self._source_loc.analyze(side.recording_id, req, check_cancelled=check)

            left, right = run(a), run(b)
            summary = {}
            payload = None
            unit = self._default_unit(metric)
            if metric == "source_localization":
                st, rs, rows, payload = compare_source_localization_results(left, right)
                summary = {k:r.provenance.model_dump(mode="json") for k,r in (("a",left),("b",right)) if r.provenance}
                unequal = (left.provenance and right.provenance and
                           left.provenance.summary_sample_count != right.provenance.summary_sample_count)
            else:
                if left.algorithm_version != right.algorithm_version or left.sfreq_hz != right.sfreq_hz:
                    raise ValueError("算法版本或有效采样率不一致")
                summary = {k:dict(version=r.algorithm_version,start_s=r.actual_start_s,end_s=r.actual_end_s,
                                  sfreq_hz=r.sfreq_hz, provenance={field:r.provenance[field] for field in
                                  ("analysis_reference","snapshot_sha256","channel_identity_sha256","preprocessing_identity")
                                  if field in r.provenance})
                           for k,r in (("a",left),("b",right))}
                if metric == "connectivity":
                    if (left.metric != right.metric or left.metric != a.connectivity_metric or
                            left.band != right.band or left.band != a.band or
                            left.band_range_hz != right.band_range_hz or left.epoch_s != right.epoch_s):
                        raise ValueError("实际连接参数不一致")
                    unit = left.metric
                    st, rs, rows, payload = compare_connectivity_matrices(
                        *selected_network(left,a), *selected_network(right,b), metric=unit, band=left.band)
                    unequal = left.clean_epoch_count != right.clean_epoch_count
                else:
                    st, rs, rows, stats = compare_specparam_results(left, right, aligned)
                    for key, result in (("a",left),("b",right)):
                        summary[key].update(filter_hz=[1,50],notch_hz=a.notch_hz,effective_duration_s=result.effective_duration_s,
                            quality={c.channel:c.quality_status for c in result.channels},
                            fit_range_hz=[result.effective_freq_min_hz,result.effective_freq_max_hz])
                    summary.update(stats)
                    if not any(r.get("delta") is not None for r in rows):
                        rs.append("Specparam 两侧无共同通过质量门的拟合，详见通道质量记录")
                    unequal = left.effective_duration_s != right.effective_duration_s
            if unequal and st != "blocked":
                st = "warning"
                rs.append("有效时长或有效窗数不同")
            return ComparisonMetricResultDto(metric=metric,status=st,reasons=rs,rows=rows,
                                             payload=payload,summary=summary,unit=unit)
        except (ValueError, SourceLocalizationUnavailableError, IcaReviewError) as exc:
            return ComparisonMetricResultDto(metric=metric, status="blocked", reasons=[str(exc)], unit="-")

    def _resolve_side(self, side: ComparisonSideRequest) -> tuple[ComparisonSideSummaryDto, Any, str, str | None, str | None]:
        rec = self._recordings.require_recording(side.recording_id)
        target = self._recordings.select_analysis_montage(rec, side.montage_id)
        sfreq = float(target.sfreq or 0)
        if not np.isfinite(sfreq) or sfreq <= 0:
            raise ComparisonDomainError(422, "录音采样率无效")
        if side.expected_source_sha256 and side.expected_source_sha256 != rec.source_sha256:
            raise ComparisonDomainError(409, "录音内容已变化，请重新固定")
        dur = float(target.duration_s or 0.0)
        if dur > 0 and exceeds_duration(0.0, side.end_s, dur):
            raise ComparisonDomainError(status_code=422, detail=f"{side.condition_label} 区间超出录音时长 {dur:.2f} s。")
        try:
            sample_range = SampleRange.from_seconds(side.start_s, side.end_s, sfreq)
        except ValueError as exc:
            raise ComparisonDomainError(status_code=422, detail=f"{side.condition_label}：{exc}") from exc
        if dur > 0 and sample_range.end_sample > round(dur * sfreq):
            raise ComparisonDomainError(status_code=422, detail=f"{side.condition_label} 区间超出录音采样范围。")
        prov = self._recordings.analysis_signal_provenance(target)
        try:
            channels, eff_ref = resolve_comparison_channels(self._recordings, rec, side, prov)
        except (SourceLocalizationUnavailableError, ValueError) as exc:
            raise ComparisonDomainError(422, f"{side.condition_label}：{exc}") from exc
        bad_spec = side.preprocessing.bad_channels.to_spec().normalized()
        interpolated_channels: list[str] = []
        if bad_spec.is_active and bad_spec.policy == "interpolate":
            bad_fold = {ch.casefold() for ch in bad_spec.channels}
            formulas = {str(f["name"]).casefold(): f for f in (prov.get("formulas") or ()) if isinstance(f, dict) and f.get("name")}
            for ch in channels:
                f = formulas.get(ch.casefold())
                inputs = [f["positive"], *f.get("negative_labels", ())] if f else [ch]
                if any(str(lbl).casefold() in bad_fold for lbl in inputs):
                    interpolated_channels.append(ch)
        prep_id = json.dumps(side.preprocessing.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        proj_id, subj_id = self._lookup_project_subject(rec.id)
        summary = ComparisonSideSummaryDto(
            recording_id=rec.id, condition_label=side.condition_label,
            source_sha256=str(getattr(rec, "source_sha256", "") or ""),
            montage_id=side.montage_id, selected_reference=side.selected_reference,
            effective_reference=eff_ref, requested_start_s=side.start_s, requested_end_s=side.end_s,
            effective_start_s=side.start_s, effective_end_s=side.end_s,
            duration_s=side.end_s - side.start_s, sfreq_hz=sfreq,
            channel_count=len(channels), effective_channels=channels,
            preprocessing_identity=prep_id,
            interpolated_channels=interpolated_channels,
            input_evidence=dict(request=side.model_dump(mode="json"), montage_sha256=prov.get("snapshot_sha256"),
                                role_sha256=prov.get("channel_identity_sha256"),
                                sample_range=sample_range.as_dict(),
                                excluded_channels=[n for n in side.channel_names if n not in channels],
                                interpolated_channels=interpolated_channels,
                                implementation=implementation_version()),
            project_key=_anon_key(proj_id, "proj"), subject_key=_anon_key(subj_id, "subj"),
        )
        return summary, target, prep_id, proj_id, subj_id

    def _lookup_project_subject(self, recording_id: str) -> tuple[str | None, str | None]:
        db_path = getattr(getattr(self._recordings, "_catalog", None), "_database_path", None)
        if db_path is None:
            return None, None
        return ProjectRepository(db_path).lookup_recording_project_subject(recording_id)

    @staticmethod
    def _verify_same_subject(*, same_recording: bool, subj_a: str | None, subj_b: str | None, confirmed: bool) -> str:
        if same_recording:
            return "same_recording"
        if subj_a and subj_b:
            if subj_a != subj_b:
                raise ComparisonDomainError(status_code=409, detail={"code": "COMPARISON_SUBJECT_CONFLICT", "message": "两侧录音属于不同受试者，禁止直接进行被试内对比。"})
            return "verified_same_subject"
        if not confirmed:
            raise ComparisonDomainError(status_code=409, detail={"code": "COMPARISON_SUBJECT_CONFIRMATION_REQUIRED", "message": "跨录音缺少稳定被试标识，需要显式确认同一受试者。"})
        return "explicitly_confirmed_same_subject"

    @staticmethod
    def _detect_overlap(same_recording: bool, a: ComparisonSideSummaryDto, b: ComparisonSideSummaryDto) -> str | None:
        if not same_recording:
            return None
        if abs(a.requested_start_s - b.requested_start_s) < 1e-6 and abs(a.requested_end_s - b.requested_end_s) < 1e-6:
            return "两侧选择了完全相同的区间（仅作一致性检查，预期差值为 0）。"
        if max(a.requested_start_s, b.requested_start_s) < min(a.requested_end_s, b.requested_end_s):
            return "注意：同一录音中 A 与 B 时间区间存在重叠。"
        return None

    @staticmethod
    def _check_global_comparability(
        req_a: ComparisonSideRequest, req_b: ComparisonSideRequest,
        sum_a: ComparisonSideSummaryDto, sum_b: ComparisonSideSummaryDto,
        prep_a: str, prep_b: str,
    ) -> list[str]:
        reasons: list[str] = []
        if abs(sum_a.duration_s - sum_b.duration_s) > 1e-6:
            reasons.append("请求时长不同，请重新选择等长窗口")
        if req_a.selected_reference != req_b.selected_reference or sum_a.effective_reference != sum_b.effective_reference:
            reasons.append(f"有效参考不一致（A: {req_a.selected_reference}/{sum_a.effective_reference} vs B: {req_b.selected_reference}/{sum_b.effective_reference}）")
        if abs(req_a.low_hz - req_b.low_hz) > 1e-6 or abs(req_a.high_hz - req_b.high_hz) > 1e-6 or req_a.notch_hz != req_b.notch_hz:
            reasons.append("两侧滤波或工频陷波参数不一致")
        if abs(sum_a.sfreq_hz - sum_b.sfreq_hz) > 1e-6:
            reasons.append(f"采样率不一致（A: {sum_a.sfreq_hz:g} Hz vs B: {sum_b.sfreq_hz:g} Hz）")
        if req_a.preprocessing.artifact_rejection != req_b.preprocessing.artifact_rejection or req_a.preprocessing.bad_channels != req_b.preprocessing.bad_channels:
            reasons.append("坏道或坏段剔除策略不一致")
        if req_a.preprocessing.artifact_removal.method != req_b.preprocessing.artifact_removal.method:
            reasons.append("去伪迹开关状态不一致（ICA 开启与关闭不可混比）")
        elif req_a.recording_id == req_b.recording_id and req_a.preprocessing.artifact_removal != req_b.preprocessing.artifact_removal:
            reasons.append("同录音 ICA 审核快照不一致")
        return reasons

    @staticmethod
    def _compute_preview_digest(req: ComparisonPreviewRequest, a: ComparisonSideSummaryDto, b: ComparisonSideSummaryDto) -> str:
        raw = json.dumps({
            "request": req.model_dump(mode="json", exclude={"preview_digest"}),
            "rule": req.rule_version, "metrics": req.metrics, "subset": req.allow_common_channel_subset,
            "a": a.model_dump(mode="json"), "b": b.model_dump(mode="json"),
        }, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _default_unit(metric: str) -> str:
        return {"psd": "uV^2", "rbp": "pp", "specparam": "1/f_exp", "connectivity": "wpli", "source_localization": "sLORETA_RMS"}.get(metric, "-")
