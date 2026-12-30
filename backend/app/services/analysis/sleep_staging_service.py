"""Orchestrates role-based offline sleep staging on unfiltered raw wideband Volts."""

from __future__ import annotations

from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
from concurrent.futures import Future
from pathlib import Path
from threading import RLock
from typing import Any, Sequence

import numpy as np

from app.models.recording import RecordingSummary
from app.services.analysis.sleep_staging_snapshot import build_sleep_staging_execution_snapshot
from app.models.sleep_staging import (
    SleepStagingChannelCandidate,
    SleepStagingEpoch,
    SleepStagingOptionsResponse,
    SleepStagingProvenance,
    SleepStagingRequest,
    SleepStagingResponse,
    SleepStagingStatistics,
)
from app.scientific.primitives import (
    MIN_SLEEP_DURATION_S,
    MIN_SLEEP_EPOCHS,
    MIN_SLEEP_SFREQ_HZ,
    SLEEP_STAGING_ALGORITHM_VERSION,
    EngineRunner,
    SleepStagingUnavailableError,
    complete_sleep_epoch_extent,
    resolve_packaged_classifier,
    run_yasa_sleep_staging,
)
from app.scientific.quality import LOW_INPUT_STD_UV
from app.services.analysis.scientific_compute_coordinator import ScientificComputeCoordinator
from app.services.analysis.sleep_review import review_projection, calibration_details
from app.services.analysis.sleep_staging_roles import (
    build_modality_warnings,
    compute_modality_mode,
    resolve_sleep_channel_selection,
)
from app.services.recordings.physiological_channel_identity import ResolvedChannelRole
from app.services.recordings.recording_channel_roles import resolve_recording_roles, role_fingerprint
from app.services.recordings.recordings import RecordingService

_CACHE_CAPACITY = 8


def _has_discontinuous_edf_header(storage_dir: Path, recording: RecordingSummary) -> bool:
    if recording.extension not in {".edf", ".bdf"}:
        return False
    path = (storage_dir / recording.stored_name).resolve()
    if not path.is_file():
        return False
    with path.open("rb") as handle:
        header = handle.read(256)
    if len(header) < 236:
        return False
    reserved = header[192:236].decode("ascii", errors="ignore").upper()
    return "EDF+D" in reserved or "BDF+D" in reserved


class SleepStagingService:
    """Computes and caches offline YASA sleep staging on raw wideband signals."""

    def __init__(
        self,
        recordings: RecordingService,
        *,
        compute_coordinator: ScientificComputeCoordinator | None = None,
        engine_runner: EngineRunner | None = None,
        cache_capacity: int = _CACHE_CAPACITY,
    ) -> None:
        self._recordings = recordings
        self._compute_coordinator = compute_coordinator
        self._engine_runner = engine_runner
        self._lock = RLock()
        self._cache = GenerationBoundedResponseCache[SleepStagingResponse](cache_capacity)
        self._inflight: dict[tuple[int, tuple[Any, ...]], Future[SleepStagingResponse]] = {}

    def invalidate_recording(self, recording_id: str) -> None:
        with self._lock:
            self._cache.invalidate_recording(recording_id)

    def clear_caches(self) -> None:
        with self._lock:
            self._cache.clear()

    def get_options(self, recording_id: str, montage_id: str | None = None) -> SleepStagingOptionsResponse:
        recording = self._recordings.require_recording(recording_id)
        target = self._select_montage(recording, montage_id)
        roles = resolve_recording_roles(self._recordings.storage_dir, target)
        provenance = self._recordings.analysis_signal_provenance(target)
        channel_pool = tuple(target.channels) if target.channels else tuple(r.name for r in roles)
        selection = resolve_sleep_channel_selection(
            roles, channel_pool, provenance.get("formulas") or (),
            explicit_eeg=None, explicit_eog=None, explicit_emg=None,
        )
        sfreq = float(target.sfreq or 0.0)
        duration_s = float(target.duration_s or 0.0)
        sample_count = int(round(duration_s * sfreq)) if sfreq > 0 else 0
        epoch_count, _, trailing_s = complete_sleep_epoch_extent(sample_count, sfreq)

        blocking_code: str | None = None
        blocking_message: str | None = None
        if not selection.eeg_candidates:
            blocking_code = "PHYSIOLOGICAL_ROLE_UNAVAILABLE"
            blocking_message = "当前录音没有可用的已确认 EEG 通道，请先在通道身份中确认。"
        elif sfreq < MIN_SLEEP_SFREQ_HZ:
            blocking_code = "SLEEP_STAGING_SAMPLING_RATE_TOO_LOW"
            blocking_message = f"睡眠分期要求采样率 >= {MIN_SLEEP_SFREQ_HZ:.0f} Hz（当前 {sfreq:.2f} Hz）。"
        elif epoch_count < MIN_SLEEP_EPOCHS:
            blocking_code = "SLEEP_STAGING_RECORDING_TOO_SHORT"
            blocking_message = f"睡眠分期至少需要 {MIN_SLEEP_DURATION_S:.0f} 秒（{MIN_SLEEP_EPOCHS} 个完整 30 秒 epoch），当前仅 {duration_s:.1f} 秒。"
        elif _has_discontinuous_edf_header(self._recordings.storage_dir, target):
            blocking_code = "SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED"
            blocking_message = "不支持非连续 EDF+D/BDF+D 文件进行整晚连续睡眠分期。"

        warnings = build_modality_warnings(selection.eog_channel, selection.emg_channel, roles) if selection.eeg_channel else []
        return SleepStagingOptionsResponse(
            recording_id=recording_id,
            montage_id=montage_id or target.selected_montage_id,
            duration_s=duration_s,
            sampling_rate_hz=sfreq,
            epoch_count=epoch_count,
            trailing_unscored_s=trailing_s,
            is_eligible=blocking_code is None,
            blocking_code=blocking_code,
            blocking_message=blocking_message,
            eeg_channels=list(selection.eeg_candidates),
            eog_channels=list(selection.eog_candidates),
            emg_channels=list(selection.emg_candidates),
            recommended_eeg_channel=selection.eeg_channel.name if selection.eeg_channel else None,
            recommended_eog_source_key=selection.eog_channel.source_key if selection.eog_channel else None,
            recommended_emg_source_key=selection.emg_channel.source_key if selection.emg_channel else None,
            predicted_modality_mode=compute_modality_mode(selection.eog_channel, selection.emg_channel) if selection.eeg_channel else None,
            warnings=warnings,
        )

    def compute_sleep_staging(self, recording_id: str, request: SleepStagingRequest) -> SleepStagingResponse:
        if request.review is not None:
            source = self.compute_sleep_staging(recording_id, request.model_copy(update={"review": None}))
            return review_projection(source, request.review)
        with self._lock:
            generation_at_start = self._cache.snapshot_generation()
        recording = self._recordings.require_recording(recording_id)
        target = self._select_montage(recording, request.montage_id)
        roles = resolve_recording_roles(self._recordings.storage_dir, target)
        role_fp = role_fingerprint(self._recordings.storage_dir, target)
        provenance = self._recordings.analysis_signal_provenance(target)
        channel_pool = tuple(target.channels) if target.channels else tuple(r.name for r in roles)
        selection = resolve_sleep_channel_selection(
            roles, channel_pool, provenance.get("formulas") or (),
            explicit_eeg=request.eeg_channel,
            explicit_eog=request.eog_source_key,
            explicit_emg=request.emg_source_key,
        )
        if selection.eeg_channel is None:
            raise SleepStagingUnavailableError(
                "PHYSIOLOGICAL_ROLE_UNAVAILABLE",
                "当前录音没有可用的已确认 EEG 通道，请先在通道身份中确认。",
            )

        eeg_cand, eog_cand, emg_cand = selection.eeg_channel, selection.eog_channel, selection.emg_channel
        effective_montage = request.montage_id or target.selected_montage_id
        classifier_sha = None
        if self._engine_runner is None:
            _, _, classifier_sha = resolve_packaged_classifier(eog_cand is not None, emg_cand is not None)
        formulas_digest = repr(tuple(
            (str(f.get("name", "")), str(f.get("positive", "")), str(f.get("negative_kind", "")), tuple(f.get("negative_labels") or ()))
            for f in (provenance.get("formulas") or ())
            if isinstance(f, dict)
        ))
        cache_key = (
            classifier_sha,
            recording.id, target.source_sha256, role_fp, effective_montage or "",
            target.import_version, target.import_physical_range_overrides_json,
            provenance.get("montage_fingerprint"),
            provenance.get("snapshot_sha256"),
            formulas_digest,
            eeg_cand.name, eog_cand.source_key if eog_cand else "none",
            emg_cand.source_key if emg_cand else "none", SLEEP_STAGING_ALGORITHM_VERSION,
        )

        flight_key = (generation_at_start, cache_key)
        with self._lock:
            cached = self._cache.get(cache_key, generation_at_start)
            if cached is not None:
                return cached
            future = self._inflight.get(flight_key)
            owner = future is None
            if owner:
                future = Future()
                self._inflight[flight_key] = future
        if not owner:
            return future.result().model_copy(deep=True)

        try:
            response = self._execute_staging(
                recording, target, roles=roles, role_fp=role_fp,
                effective_montage=effective_montage, eeg_cand=eeg_cand,
                eog_cand=eog_cand, emg_cand=emg_cand, provenance_info=provenance,
            )
            with self._lock:
                current_role_fp = role_fingerprint(self._recordings.storage_dir, self._recordings.require_recording(recording_id))
                if current_role_fp == role_fp:
                    self._cache.put_snapshot_if_current(cache_key, recording_id, generation_at_start, response)
            future.set_result(response)
            return response.model_copy(deep=True)
        except BaseException as exc:
            future.set_exception(exc)
            future.exception()
            raise
        finally:
            with self._lock:
                self._inflight.pop(flight_key, None)

    def _select_montage(self, recording: RecordingSummary, montage_id: str | None) -> RecordingSummary:
        if not montage_id:
            return recording
        try:
            return self._recordings.select_analysis_montage(recording, montage_id)
        except KeyError as exc:
            raise SleepStagingUnavailableError("SLEEP_STAGING_CHANNEL_INVALID", f"未找到导联快照：{montage_id}") from exc
        except ValueError as exc:
            raise SleepStagingUnavailableError("SLEEP_STAGING_CHANNEL_INVALID", str(exc)) from exc

    def _execute_staging(
        self,
        recording: RecordingSummary,
        target: RecordingSummary,
        *,
        roles: Sequence[ResolvedChannelRole],
        role_fp: str,
        effective_montage: str | None,
        eeg_cand: SleepStagingChannelCandidate,
        eog_cand: SleepStagingChannelCandidate | None,
        emg_cand: SleepStagingChannelCandidate | None,
        provenance_info: dict[str, Any],
    ) -> SleepStagingResponse:
        if _has_discontinuous_edf_header(self._recordings.storage_dir, target):
            raise SleepStagingUnavailableError(
                "SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED",
                "不支持非连续 EDF+D/BDF+D 文件进行整晚连续睡眠分期。",
            )

        with self._recordings.open_access_session(target, analysis_montage_id=effective_montage) as eeg_session:
            sfreq = float(eeg_session.sampling_rate_hz)
            total_samples = int(eeg_session.sample_count)
            if sfreq < MIN_SLEEP_SFREQ_HZ:
                raise SleepStagingUnavailableError(
                    "SLEEP_STAGING_SAMPLING_RATE_TOO_LOW",
                    f"睡眠分期要求采样率 >= {MIN_SLEEP_SFREQ_HZ:.0f} Hz（当前 {sfreq:.2f} Hz）。",
                )
            epoch_count, scored_samples, _ = complete_sleep_epoch_extent(total_samples, sfreq)
            if epoch_count < MIN_SLEEP_EPOCHS:
                raise SleepStagingUnavailableError(
                    "SLEEP_STAGING_RECORDING_TOO_SHORT",
                    f"睡眠分期至少需要 {MIN_SLEEP_DURATION_S:.0f} 秒（{MIN_SLEEP_EPOCHS} 个完整 30 秒 epoch）。",
                )
            eeg_block = eeg_session.read_samples(0, scored_samples, channels=[eeg_cand.name])
            if eeg_block.unavailable_intervals:
                raise SleepStagingUnavailableError(
                    "SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED",
                    "睡眠分期主 EEG 通道在有效区间内存在采集缺口，禁止补零。",
                )
            columns = [eeg_block.values_v[:, 0]]
            signal_view_sha256 = eeg_session.identity.signal_view_sha256
            source_sha256 = eeg_session.identity.source_sha256

        aux_names = [cand.name for cand in (eog_cand, emg_cand) if cand is not None]
        if aux_names:
            with self._recordings.open_access_session(recording, raw_voltage_channels=True) as aux_session:
                if (
                    aux_session.identity.source_sha256 != source_sha256
                    or aux_session.sample_count != total_samples
                    or aux_session.sampling_rate_hz != sfreq
                ):
                    raise SleepStagingUnavailableError(
                        "SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED",
                        "辅助通道读取会话与主 EEG 源身份或样本网格不一致。",
                    )
                aux_block = aux_session.read_samples(0, scored_samples, channels=aux_names)
                if aux_block.unavailable_intervals:
                    raise SleepStagingUnavailableError(
                        "SLEEP_STAGING_SOURCE_GAPS_UNSUPPORTED",
                        "睡眠分期辅助通道在有效区间内存在采集缺口，禁止补零。",
                    )
                for col_idx in range(len(aux_names)):
                    columns.append(aux_block.values_v[:, col_idx])

        signals_v = np.column_stack(columns)

        def _compute():
            return run_yasa_sleep_staging(
                signals_v, sfreq, eeg_name=eeg_cand.name,
                eog_name=eog_cand.name if eog_cand else None,
                emg_name=emg_cand.name if emg_cand else None,
                total_samples=total_samples, engine_runner=self._engine_runner,
            )

        if self._compute_coordinator is not None:
            with self._compute_coordinator.acquire("interactive"):
                result = _compute()
        else:
            result = _compute()

        mode = compute_modality_mode(eog_cand, emg_cand)
        warnings = build_modality_warnings(eog_cand, emg_cand, roles)
        if result.low_input_std_uv:
            names = {"EEG": eeg_cand.name, "EOG": eog_cand.name if eog_cand else ""}
            readings = "、".join(
                f"{role}（{names[role]}）：{value:.2f} µV" for role, value in result.low_input_std_uv.items()
            )
            warnings.append(
                f"睡眠分期输入幅值偏低（30 秒片段标准差中位数：{readings}，提示阈值 {LOW_INPUT_STD_UV:g} µV）。"
                "可能影响分期，包括漏判 N3。请核对通道接线、原始单位与导出增益；本次仍按原始幅值计算。"
            )
        calibration = calibration_details(self._recordings.storage_dir, recording)
        if calibration:
            warnings.append("已应用导入量程校准，请核对设备增益。详情见下方模型信息。")
        if any(result.flags):
            warnings.append(f"{sum(bool(x) for x in result.flags)} 个窗存在局部恒值，请复核。")
        execution_snapshot = build_sleep_staging_execution_snapshot(
            recording_id=recording.id,
            source_sha256=source_sha256,
            algorithm_version=SLEEP_STAGING_ALGORITHM_VERSION,
            sfreq_hz=sfreq,
            epoch_count=result.statistics.epoch_count,
            epoch_duration_s=result.statistics.epoch_duration_s,
            trailing_unscored_s=result.trailing_unscored_s,
            engine_name=result.engine_name,
            engine_version=result.engine_version,
            classifier_model_id=result.classifier_model_id,
            modality_mode=mode,
            eeg_channel=eeg_cand.name,
            eog_channel=eog_cand.name if eog_cand else None,
            emg_channel=emg_cand.name if emg_cand else None,
            effective_montage=effective_montage,
            analysis_reference=provenance_info.get("analysis_reference"),
            signal_view_sha256=signal_view_sha256,
            warnings=warnings,
        )
        return SleepStagingResponse(
            recording_id=recording.id,
            epochs=[
                SleepStagingEpoch(
                    epoch_index=ep.epoch_index, start_s=ep.start_s, end_s=ep.end_s,
                    quality_flags=result.flags[ep.epoch_index],
                    stage=ep.stage, confidence=ep.confidence, probabilities=ep.probabilities,  # type: ignore[arg-type]
                )
                for ep in result.epochs
            ],
            statistics=SleepStagingStatistics(
                epoch_count=result.statistics.epoch_count,
                epoch_duration_s=result.statistics.epoch_duration_s,
                tib_min=result.statistics.tib_min,
                spt_min=result.statistics.spt_min,
                tst_min=result.statistics.tst_min,
                waso_min=result.statistics.waso_min,
                sleep_efficiency_pct=result.statistics.sleep_efficiency_pct,
                sleep_maintenance_efficiency_pct=result.statistics.sleep_maintenance_efficiency_pct,
                sleep_onset_latency_min=result.statistics.sleep_onset_latency_min,
                rem_latency_min=result.statistics.rem_latency_min,
                stage_durations_min=result.statistics.stage_durations_min,  # type: ignore[arg-type]
                stage_percentages=result.statistics.stage_percentages,  # type: ignore[arg-type]
            ),
            provenance=SleepStagingProvenance(
                algorithm_version=SLEEP_STAGING_ALGORITHM_VERSION,
                engine_name=result.engine_name,
                engine_version=result.engine_version,
                lightgbm_version=result.lightgbm_version,
                classifier_model_id=result.classifier_model_id,
                classifier_sha256=result.classifier_sha256,
                modality_mode=mode,
                eeg_channel=eeg_cand.name,
                eeg_source_key=eeg_cand.source_key,
                eog_channel=eog_cand.name if eog_cand else None,
                eog_source_key=eog_cand.source_key if eog_cand else None,
                eog_channel_role="eog_proxy" if (eog_cand and eog_cand.is_eog_proxy) else ("dedicated_eog" if eog_cand else None),
                emg_channel=emg_cand.name if emg_cand else None,
                emg_source_key=emg_cand.source_key if emg_cand else None,
                montage_id=effective_montage,
                analysis_reference=provenance_info.get("analysis_reference"),
                source_sha256=source_sha256,
                signal_view_sha256=signal_view_sha256,
                role_fingerprint=role_fp,
                sampling_rate_hz=sfreq,
                epoch_count=result.statistics.epoch_count,
                trailing_unscored_s=result.trailing_unscored_s,
                median_std_uv=result.median_std_uv, calibration=calibration,
                preprocessing_note="未经过 1–50 Hz 带通滤波的原始宽带物理 V（YASA 内部 100 Hz 重采样与 0.4–30 Hz 滤波）",
                warnings=warnings,
            ),
            execution_snapshot=execution_snapshot,
        )
