"""Multi-window & cross-recording comparison service (G3; production cross-recording gate OFF by default)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from .comparison_errors import ComparisonDomainError
import numpy as np

from app.core.config import DATABASE_PATH
from app.models.comparison_multi import (
    IdentityCorrectionRequest,
    IdentityCorrectionResponse,
    MULTI_COMPARISON_RULE_VERSION,
    MultiWindowComparisonComputeRequest,
    MultiWindowComparisonPreviewRequest,
    MultiWindowComparisonResponse,
    MultiWindowEntryDto,
    MultiWindowMetricSummaryDto,
    MultiWindowSideItem,
)
from app.scientific.primitives import align_canonical_channels
from app.scientific.primitives import (
    check_windows_non_overlapping,
    compare_condition_summaries,
    summarize_condition_windows,
)
from .comparison_inputs import metric_reasons
from .comparison_window_metrics import WindowMetrics, SOURCE_KEYS, band_bounds
from app.scientific.contracts.artifact_removal import IcaReviewError
from app.scientific.primitives import SourceLocalizationUnavailableError
from app.services.analysis.comparison_multi_support import RecordingIdentityRegistry, build_multi_window_exports

_UNIT_MAP = {
    "psd": ("uV^2/Hz", "uV^2/Hz"),
    "rbp": ("%", "pp"),
    "specparam": ("exponent", "delta_exponent"),
    "connectivity": ("strength", "delta_strength"),
    **{key: ("%", "pp") if key.endswith("_li") else ("sLORETA_RMS", "sLORETA_RMS") for key in SOURCE_KEYS},
}


def _anon_key(raw: str, prefix: str) -> str:
    return f"{prefix}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]}"


class MultiWindowComparisonService:
    """Executes equal-weight non-overlapping multi-window comparisons with audited identity checks."""

    def __init__(
        self,
        comparison_service: Any,
        recordings: Any,
        *,
        database_path: Path = DATABASE_PATH,
        allow_cross_recording: bool = False,
    ) -> None:
        self._cmp = comparison_service
        self._recordings = recordings
        self._db_path = Path(database_path)
        self.allow_cross_recording = bool(allow_cross_recording)
        self._registry = RecordingIdentityRegistry(self._db_path)

    def record_identity_correction(self, req: IdentityCorrectionRequest) -> IdentityCorrectionResponse:
        rec = self._recordings.require_recording(req.recording_id)
        sha = str(getattr(rec, "source_sha256", "") or "")
        return self._registry.record_correction(req, sha)

    def _get_identity(self, recording_id: str) -> dict[str, Any] | None:
        return self._registry.get(recording_id)

    def preview(self, request: MultiWindowComparisonPreviewRequest) -> MultiWindowComparisonResponse:
        return self._evaluate(request, execute=False)

    def compute(
        self,
        request: MultiWindowComparisonComputeRequest,
        *,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> MultiWindowComparisonResponse:
        return self._evaluate(request, execute=True, check_cancelled=check_cancelled)

    def _evaluate(
        self,
        request: MultiWindowComparisonPreviewRequest,
        *,
        execute: bool,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> MultiWindowComparisonResponse:
        check_cancelled()
        same_recording, id_versions = self._validate_membership(request)
        resolved_a = [self._resolve_item("A", item) for item in request.condition_a_windows]
        resolved_b = [self._resolve_item("B", item) for item in request.condition_b_windows]
        valid = [r for r in (*resolved_a, *resolved_b) if r["ok"]]
        digest_payload = {
            "effective": [r["summary"].model_dump(mode="json") if r["ok"] else r["error"]
                          for r in (*resolved_a, *resolved_b)],
            "rule_version": request.rule_version,
            "pairing_mode": request.pairing_mode,
            "identity_versions": id_versions,
            "metrics": request.metrics,
            "allow_subset": request.allow_common_channel_subset,
            "a": [x.model_dump(mode="json") for x in request.condition_a_windows],
            "b": [x.model_dump(mode="json") for x in request.condition_b_windows],
        }
        preview_digest = hashlib.sha256(
            json.dumps(digest_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        if execute and getattr(request, "preview_digest", None) != preview_digest:
            raise ComparisonDomainError(409, detail={"code": "COMPARISON_PREVIEW_STALE", "message": "输入或身份版本已变更，请重新预检。"})

        global_block, overlaps, align_status, align_reasons, issues = self._align(
            request, valid, resolved_a, resolved_b)
        metrics = {key: m for m in request.metrics for key in (SOURCE_KEYS if m == "source_localization" else (m,))}
        entries, per_metric_vals = self._measure_windows(
            request, resolved_a, resolved_b, metrics, execute, check_cancelled,
            global_block, align_status, align_reasons, issues)
        summaries = self._summarize(
            request, resolved_a, resolved_b, metrics, execute, entries, per_metric_vals,
            global_block, overlaps, align_status, align_reasons, issues)
        if execute:
            self._verify_snapshot((*resolved_a, *resolved_b), id_versions, check_cancelled)
        cmp_id = uuid4().hex[:16]
        csv_text, sidecar_text, export_sha = self._build_exports(cmp_id, request.pairing_mode, entries, summaries, preview_digest)
        return MultiWindowComparisonResponse(
            comparison_id=cmp_id,
            rule_version=MULTI_COMPARISON_RULE_VERSION,
            preview_digest=preview_digest,
            same_recording=same_recording,
            cross_recording_gate_enabled=self.allow_cross_recording,
            pairing_mode=request.pairing_mode,
            identity_versions=id_versions,
            windows=entries,
            summaries=summaries,
            provenance={"preview_digest": preview_digest, "identity_versions": id_versions, "same_recording": same_recording},
            csv_content=csv_text,
            sidecar_json=sidecar_text,
            export_sha256=export_sha,
        )

    def _validate_membership(self, request):
        if request.rule_version != MULTI_COMPARISON_RULE_VERSION:
            raise ComparisonDomainError(422, detail=f"不支持的多窗对比规则版本：{request.rule_version}")

        all_items = [*request.condition_a_windows, *request.condition_b_windows]
        rec_ids = sorted({item.recording_id for item in all_items})
        same_recording = len(rec_ids) == 1

        if not same_recording and not self.allow_cross_recording:
            raise ComparisonDomainError(
                409,
                detail={
                    "code": "PAIR_VALIDATION_PENDING",
                    "message": "跨录音生产门禁已关闭：需完成真实同人配对验收 G3 后开放。",
                },
            )

        id_versions: dict[str, int] = {}
        subj_keys: set[str] = set()
        proj_ids: set[str] = set()
        sha_to_rec: dict[str, str] = {}
        for rid in rec_ids:
            rec = self._recordings.require_recording(rid)
            sha = str(getattr(rec, "source_sha256", "") or "")
            if sha and sha in sha_to_rec and sha_to_rec[sha] != rid:
                raise ComparisonDomainError(409, detail={"code": "DUPLICATE_RECORDING_IMPORT", "message": "检测到相同内容摘要的重复导入录音。"})
            sha_to_rec[sha] = rid
            reg = self._get_identity(rid)
            if reg is not None:
                if reg["source_sha256"] != sha or any(
                    getattr(item, field) not in (None, reg[field]) for item in all_items if item.recording_id == rid
                    for field in ("subject_key", "session_key", "project_id")
                ):
                    raise ComparisonDomainError(409, detail="登记身份或录音内容发生冲突")
                id_versions[rid] = int(reg["identity_version"])
                subj_keys.add(str(reg["subject_key"]))
                proj_ids.add(str(reg["project_id"]))
            else:
                id_versions[rid] = 0
                if not same_recording:
                    raise ComparisonDomainError(409, detail={"code": "MISSING_SUBJECT_IDENTITY", "message": "跨录音需要登记身份。"})

        if len(subj_keys) > 1:
            raise ComparisonDomainError(409, detail={"code": "SUBJECT_IDENTITY_CONFLICT", "message": "两侧录音受试者身份冲突，禁止跨受试者比较。"})
        if len(proj_ids) > 1:
            raise ComparisonDomainError(409, detail={"code": "PROJECT_BOUNDARY_CONFLICT", "message": "两侧录音不属于同一项目边界。"})

        # Check pair_key uniqueness per condition if paired_windows
        if request.pairing_mode == "paired_windows":
            for label, items in (("A", request.condition_a_windows), ("B", request.condition_b_windows)):
                pkeys = [x.pair_key for x in items if x.pair_key]
                if len(pkeys) != len(set(pkeys)):
                    raise ComparisonDomainError(422, detail=f"条件 {label} 存在重复的 pair_key，无法配对。")

                if len(pkeys) != len(items):
                    raise ComparisonDomainError(422, detail="成对统计必须逐窗指定配对键")
            if {x.pair_key for x in request.condition_a_windows} != {x.pair_key for x in request.condition_b_windows}:
                raise ComparisonDomainError(422, detail="两侧配对键集合不一致")
        return same_recording, id_versions

    def _align(self, request, valid, resolved_a, resolved_b):
        # Enforce homogeneous sampling rate across all valid windows (no auto-resampling).
        sfreqs = {round(r["sfreq"], 6) for r in (*resolved_a, *resolved_b) if r["ok"]}
        global_block: list[str] = []
        if len(sfreqs) > 1:
            global_block.append(f"HETEROGENEOUS_SAMPLING_RATE:{sorted(sfreqs)}")

        for r in valid[1:]:
            first = valid[0]
            global_block.extend(self._cmp._check_global_comparability(
                first["item"], r["item"], first["summary"], r["summary"],
                first["summary"].preprocessing_identity, r["summary"].preprocessing_identity))
        global_block = list(dict.fromkeys(global_block))

        # Overlap checks within each condition (by recording)
        overlaps: dict[str, bool] = {"A": False, "B": False}
        for lbl, grp in (("A", request.condition_a_windows), ("B", request.condition_b_windows)):
            by_rec: dict[str, list[tuple[float, float]]] = {}
            for item in grp:
                by_rec.setdefault(item.recording_id, []).append((item.start_s, item.end_s))
            if any(not check_windows_non_overlapping(ivs) for ivs in by_rec.values()):
                overlaps[lbl] = True

        # Channel alignment
        ch_sets = [r["summary"].effective_channels for r in (*resolved_a, *resolved_b) if r["ok"]]
        align_status = "comparable"
        align_reasons: list[str] = []
        if ch_sets:
            common = ch_sets[0]
            for cs in ch_sets[1:]:
                aligned, st, rsn = align_canonical_channels(common, cs, allow_subset=request.allow_common_channel_subset)
                if st == "blocked":
                    align_status = "blocked"
                    align_reasons.extend(rsn)
                    break
                if st == "warning":
                    align_status = "warning"
                    align_reasons.extend(rsn)
                common = [p.label_a if hasattr(p, "label_a") else (p[0] if isinstance(p, tuple) else p) for p in aligned]

        issues = {}
        if valid and align_status != "blocked":
            for r in valid:
                pairs, _, _ = align_canonical_channels(common, r["summary"].effective_channels, allow_subset=True)
                r["side"] = r["item"].model_copy(update={"channel_names": [p.label_b for p in pairs]})
            base = valid[0]["side"]
            for metric in request.metrics:
                for r in valid:
                    side = r["side"]
                    errors = metric_reasons(metric, base, side, align_status)
                    if metric in ("psd", "rbp"):
                        try:
                            if band_bounds(base) != band_bounds(side):
                                errors.append("目标频段不一致")
                        except ValueError as exc:
                            errors.append(str(exc))
                    if errors:
                        issues[metric] = "; ".join(errors)
                        break
        return global_block, overlaps, align_status, align_reasons, issues

    def _measure_windows(self, request, resolved_a, resolved_b, metrics, execute, check_cancelled,
                         global_block, align_status, align_reasons, issues):
        runner = WindowMetrics(self._cmp, check_cancelled)
        entries: list[MultiWindowEntryDto] = []
        per_metric_vals: dict[str, dict[str, list[tuple[MultiWindowSideItem, float | None, float]]]] = {
            m: {"A": [], "B": []} for m in metrics
        }

        for r in (*resolved_a, *resolved_b):
            check_cancelled()
            cond = r["cond"]
            item: MultiWindowSideItem = r["item"]
            if not r["ok"]:
                entries.append(MultiWindowEntryDto(
                    condition=cond, window_key=item.window_key, pair_key=item.pair_key,
                    recording_key=_anon_key(r["rec_sha"] or item.recording_id, "rec"),
                    start_s=item.start_s, end_s=item.end_s, effective_duration_s=0.0,
                    status="excluded", exclusion_reason=r["error"],
                ))
                for m in metrics:
                    per_metric_vals[m][cond].append((item, None, 0.0))
                continue
            vals: dict[str, float] = {}
            dur = float(r["summary"].duration_s)
            evidence = {"channels": r.get("side", item).channel_names, "reference": r["summary"].effective_reference,
                        "band": item.band, "montage_sha256": r["summary"].input_evidence.get("montage_sha256")}
            errors = dict(issues)
            if execute and not global_block and align_status != "blocked":
                for metric in dict.fromkeys(request.metrics):
                    if metric in errors:
                        continue
                    try:
                        values = runner.measure(metric, r["side"], evidence)
                        vals.update(values)
                        for key, parent in metrics.items():
                            if parent == metric and key not in values:
                                errors[key] = "缺少有效脑叶统计"
                    except IcaReviewError:
                        raise
                    except (ValueError, SourceLocalizationUnavailableError) as exc:
                        errors[metric] = str(exc)
            check_cancelled()
            if global_block or align_status == "blocked":
                errors["input"] = "; ".join(global_block + align_reasons)
            excl_reason = "; ".join(f"{k}:{v}" for k, v in errors.items()) or None
            lengths = {m: min(dur, evidence.get(metrics[m], {}).get("duration_s", dur)) for m in vals}
            entries.append(MultiWindowEntryDto(
                condition=cond, window_key=item.window_key, pair_key=item.pair_key,
                recording_key=_anon_key(r["rec_sha"] or item.recording_id, "rec"),
                start_s=item.start_s, end_s=item.end_s, effective_duration_s=min(lengths.values(), default=0.0),
                status=("partial" if vals else "excluded") if errors else "valid",
                exclusion_reason=excl_reason, metric_errors=errors, evidence=evidence,
                values={k: v for k, v in vals.items() if np.isfinite(v)},
            ))
            for m in metrics:
                v = vals.get(m)
                per_metric_vals[m][cond].append((item, v if (v is not None and np.isfinite(v)) else None, lengths.get(m, 0.0)))
        return entries, per_metric_vals

    @staticmethod
    def _summarize(request, resolved_a, resolved_b, metrics, execute, entries, per_metric_vals,
                   global_block, overlaps, align_status, align_reasons, issues):
        summaries: list[MultiWindowMetricSummaryDto] = []
        for m in metrics:
            unit, delta_unit = _UNIT_MAP.get(m, ("unit", "delta"))
            if global_block or align_status == "blocked":
                summaries.append(MultiWindowMetricSummaryDto(
                    metric=m, label=m.upper(), unit=unit, delta_unit=delta_unit, status="blocked",
                    n_valid_a=0, n_excluded_a=len(resolved_a), n_valid_b=0, n_excluded_b=len(resolved_b),
                    reasons=[*global_block, *align_reasons],
                ))
                continue
            sa = summarize_condition_windows(
                [v for _, v, _ in per_metric_vals[m]["A"]],
                [d for _, _, d in per_metric_vals[m]["A"]],
                intervals_s=[(x.start_s, x.end_s) for x in request.condition_a_windows] if overlaps["A"] else (),
            )
            sb = summarize_condition_windows(
                [v for _, v, _ in per_metric_vals[m]["B"]],
                [d for _, _, d in per_metric_vals[m]["B"]],
                intervals_s=[(x.start_s, x.end_s) for x in request.condition_b_windows] if overlaps["B"] else (),
            )
            pa = {x.pair_key: v for x, v, _ in per_metric_vals[m]["A"] if x.pair_key and v is not None}
            pb = {x.pair_key: v for x, v, _ in per_metric_vals[m]["B"] if x.pair_key and v is not None}
            delta = compare_condition_summaries(
                sa, sb, metric_name=m, unit=delta_unit, mode=request.pairing_mode, paired_a=pa, paired_b=pb,
            )
            errors = [e.metric_errors.get(m) or e.metric_errors.get(metrics[m]) or
                      (e.exclusion_reason if e.status == "excluded" else None) for e in entries]
            reasons = list(dict.fromkeys([*delta.reasons, *align_reasons, *filter(None, errors)]))
            if execute and delta.status != "blocked":
                ev = [e.evidence.get(metrics[m], {}) for e in entries if m in e.values]
                counts = {tuple(x.get("finite_samples", [])) or x.get("epochs") or x.get("samples") for x in ev}
                if len(counts) > 1:
                    reasons.append("有效样本数或有效窗数不同")
            if not execute:
                reasons = [v for v in reasons if v != "NO_VALID_WINDOWS"]
                status = "blocked" if metrics[m] in issues or not any(r["ok"] for r in resolved_a) or not any(r["ok"] for r in resolved_b) or overlaps["A"] or overlaps["B"] else ("warning" if align_status == "warning" else "comparable")
            else:
                status = delta.status if delta.status == "blocked" else ("warning" if (delta.status == "warning" or reasons or align_status == "warning") else "comparable")
            summaries.append(MultiWindowMetricSummaryDto(
                metric=m, label=m.upper(), unit=unit, delta_unit=delta_unit, status=status,  # type: ignore[arg-type]
                n_valid_a=sa.n_valid, n_excluded_a=sa.n_excluded, mean_a=sa.mean, median_a=sa.median, sample_std_a=sa.sample_std,
                n_valid_b=sb.n_valid, n_excluded_b=sb.n_excluded, mean_b=sb.mean, median_b=sb.median, sample_std_b=sb.sample_std,
                delta_mean=delta.delta_mean, delta_median=delta.delta_median, delta_sample_std=delta.delta_sample_std,
                n_pairs=delta.n_pairs, reasons=reasons,
            ))
        return summaries

    def _verify_snapshot(self, windows, id_versions, check_cancelled):
        for r in windows:
            check_cancelled()
            latest = self._resolve_item(r["cond"], r["item"])
            identity = self._get_identity(r["item"].recording_id) or {}
            if (latest.get("summary") != r.get("summary") or latest.get("error") != r.get("error")
                    or latest["rec_sha"] != r["rec_sha"]
                    or identity.get("identity_version", 0) != id_versions[r["item"].recording_id]):
                raise ComparisonDomainError(409, detail={"code": "COMPARISON_PREVIEW_STALE", "message": "计算期间输入已变化"})

    def _resolve_item(self, cond: str, item: MultiWindowSideItem) -> dict[str, Any]:
        try:
            summary, rec, _, _, _ = self._cmp._resolve_side(item)
            return {"ok": True, "cond": cond, "item": item, "summary": summary, "rec_sha": str(getattr(rec, "source_sha256", "")), "sfreq": float(summary.sfreq_hz)}
        except ComparisonDomainError as exc:
            return {"ok": False, "cond": cond, "item": item, "error": str(exc.detail), "rec_sha": "", "sfreq": 0.0}
        except ValueError as exc:
            return {"ok": False, "cond": cond, "item": item, "error": str(exc), "rec_sha": "", "sfreq": 0.0}

    @staticmethod
    def _build_exports(cmp_id: str, mode: str, entries: list[MultiWindowEntryDto], summaries: list[MultiWindowMetricSummaryDto], digest: str) -> tuple[str, str, str]:
        return build_multi_window_exports(cmp_id, mode, entries, summaries, digest)
