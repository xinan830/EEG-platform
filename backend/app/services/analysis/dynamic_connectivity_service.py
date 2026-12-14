"""Service orchestration, bounded batching, compute coordination, and caching for dynamic connectivity."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from threading import RLock
from typing import Any, Callable

from app.models.dynamic_connectivity import (
    DynamicConnectivityStatesRequest,
    DynamicConnectivityStatesResponse,
)
from app.services.analysis.dynamic_connectivity_response import build_dynamic_connectivity_response
from app.scientific.contracts.preprocessing import (
    ArtifactRejectionSpec,
    ArtifactRemovalSpec,
    BadChannelSpec,
    OfflinePreprocessingSpec,
    ScientificFilterSpec,
)
from app.scientific.primitives import (
    BAND_LABELS,
    ConnectivityUnavailableError,
    DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
    MIN_CLEAN_EPOCHS,
    NON_CORTICAL_CHANNEL_KEYS,
    canonical_channel_key,
    cluster_connectivity_states,
    extract_windowed_connectivity,
    generate_sample_grid,
    min_window_duration_for_band,
)
from app.services.analysis.connectivity_service import _is_single_electrode_formula
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
    scientific_channel_names,
)

try:
    IMPLEMENTATION_IDENTITY = f"brain-platform-backend-{version('brain-platform-backend')}"
except PackageNotFoundError:
    IMPLEMENTATION_IDENTITY = "brain-platform-backend-0.1.0"


class DynamicConnectivityExecutionControl:
    """Cooperative cancellation hook passed to preprocessing and scientific workers."""

    def __init__(self, check_cancelled: Callable[[], None], request_id: str | None = None) -> None:
        self.request_id = request_id
        self._check_cancelled = check_cancelled

    def check_cancelled(self) -> None:
        self._check_cancelled()

    def window_started(self) -> None:
        self._check_cancelled()

    def window_completed(self) -> None:
        self._check_cancelled()


class DynamicConnectivityService:
    """Computes dynamic functional connectivity states with bounded cache and compute coordination."""

    def __init__(
        self,
        recordings: Any,
        offline_preprocessing: Any,
        *,
        compute_coordinator: Any | None = None,
        max_cache_entries: int = 16,
    ) -> None:
        self._recordings = recordings
        self._offline_preprocessing = offline_preprocessing
        self._coordinator = compute_coordinator
        self._max_cache_entries = max(4, int(max_cache_entries))
        self._cache_lock = RLock()
        self._cache: OrderedDict[str, tuple[str, int, DynamicConnectivityStatesResponse]] = OrderedDict()
        self._generation = 0

    def clear_caches(self) -> None:
        with self._cache_lock:
            self._generation += 1
            self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        with self._cache_lock:
            self._generation += 1
            keys = [k for k, (rid, _, _) in self._cache.items() if rid == recording_id]
            for k in keys:
                self._cache.pop(k, None)
            return len(keys)

    @staticmethod
    def _build_cache_key(
        recording_id: str,
        source_identity: str,
        roles_sig: str,
        montage_name: str,
        effective_ref: str,
        ordered_channels: list[str],
        request: DynamicConnectivityStatesRequest,
    ) -> str:
        payload = json.dumps(
            {
                "algo": DYNAMIC_CONNECTIVITY_ALGORITHM_VERSION,
                "impl": IMPLEMENTATION_IDENTITY,
                "rec": recording_id,
                "src": source_identity,
                "roles": roles_sig,
                "montage": montage_name,
                "ref": effective_ref,
                "channels": ordered_channels,
                "req": request.model_dump(mode="json"),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    def compute_states(
        self,
        recording_id: str,
        request: DynamicConnectivityStatesRequest,
        *,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> DynamicConnectivityStatesResponse:
        check_cancelled()
        with self._cache_lock:
            gen = self._generation
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

        # Pre-validate band minimum window duration & grid bounds before full preprocessing.
        est_sfreq = getattr(target_recording, "sfreq", None)
        if est_sfreq is not None and float(est_sfreq) > 0.0:
            sfreq_val = float(est_sfreq)
            min_samples, min_sec = min_window_duration_for_band(request.band, sfreq_val)
            if int(round(request.window_s * sfreq_val)) < min_samples:
                raise ConnectivityUnavailableError(
                    "INSUFFICIENT_WINDOW_DURATION",
                    f"{BAND_LABELS[request.band]} 至少需要 {min_sec:g} 秒窗长，以取得 {MIN_CLEAN_EPOCHS} 个互不重叠分段。",
                )
            est_samples = getattr(target_recording, "sample_count", None)
            if est_samples is None and getattr(target_recording, "duration_s", None) is not None:
                est_samples = int(round(float(target_recording.duration_s) * sfreq_val))
            if est_samples is not None and int(est_samples) > 0:
                generate_sample_grid(
                    start_s=request.start_s,
                    end_s=request.end_s,
                    total_samples=int(est_samples),
                    sfreq_hz=sfreq_val,
                    window_s=request.window_s,
                    step_s=request.step_s,
                )

        bad_spec, art_spec, rem_spec = (
            request.preprocessing.to_specs() if request.preprocessing is not None else (None, None, None)
        )
        filters = ScientificFilterSpec(
            request.low_hz,
            request.high_hz,
            request.notch_hz,
            scope="contiguous_clean_segments",
        )
        prep_spec = OfflinePreprocessingSpec(
            filter_spec=filters,
            bad_channels=bad_spec if bad_spec is not None else BadChannelSpec(),
            artifact_rejection=art_spec if art_spec is not None else ArtifactRejectionSpec(),
            artifact_removal=rem_spec if rem_spec is not None else ArtifactRemovalSpec(),
        )
        control = DynamicConnectivityExecutionControl(check_cancelled, request_id=request_id)
        lease = self._coordinator.acquire("batch", check_cancelled) if self._coordinator is not None else None
        try:
            prepared = self._offline_preprocessing.prepare_continuous(
                target_recording,
                preprocessing_spec=prep_spec,
                execution_context=control,
                low_hz=request.low_hz,
                high_hz=request.high_hz,
                notch_hz=request.notch_hz,
                bad_channel_spec=bad_spec if (bad_spec and bad_spec.is_active) else None,
                artifact_rejection_spec=art_spec if (art_spec and art_spec.is_active) else None,
                artifact_removal_spec=rem_spec if (rem_spec and rem_spec.is_active) else None,
            )
            check_cancelled()

            scientific = {name.casefold() for name in scientific_channel_names(self._recordings, target_recording)}
            provenance_info = self._recordings.analysis_signal_provenance(target_recording)
            formulas = provenance_info.get("formulas") or []
            formula_by_name: dict[str, dict] = {}
            duplicate_formulas: set[str] = set()
            for formula in formulas:
                if not isinstance(formula, dict) or not formula.get("name"):
                    continue
                key = str(formula["name"]).strip().casefold()
                if key in formula_by_name:
                    duplicate_formulas.add(key)
                formula_by_name[key] = formula

            storage_dir = getattr(self._recordings, "storage_dir", None)
            roles = (
                resolve_recording_roles(storage_dir, target_recording)
                if (storage_dir is not None and hasattr(target_recording, "extension"))
                else ()
            )
            roles_sig = str(role_fingerprint(storage_dir, target_recording) or "") if roles else ""
            excluded_non_cortical: list[str] = [r.name for r in roles if not r.identity.is_eeg_primary]
            seen_excluded = {c.casefold() for c in excluded_non_cortical}

            cortical_indices: list[int] = []
            cortical_channels: list[str] = []
            for idx, ch_name in enumerate(prepared.channel_names):
                ch_fold = ch_name.casefold()
                if ch_fold not in scientific or canonical_channel_key(ch_name) in NON_CORTICAL_CHANNEL_KEYS:
                    if ch_fold not in seen_excluded:
                        excluded_non_cortical.append(ch_name)
                        seen_excluded.add(ch_fold)
                    continue
                if formulas:
                    formula = formula_by_name.get(ch_fold)
                    valid_formula = ch_fold not in duplicate_formulas and formula is not None and _is_single_electrode_formula(ch_name, formula)
                    if not valid_formula:
                        if ch_fold not in seen_excluded:
                            excluded_non_cortical.append(ch_name)
                            seen_excluded.add(ch_fold)
                        continue
                cortical_indices.append(idx)
                cortical_channels.append(ch_name)

            if len(cortical_channels) < 2:
                raise ConnectivityUnavailableError(
                    "INSUFFICIENT_CORTICAL_CHANNELS",
                    "去除非皮层参考导联后不足 2 个有效通道，无法计算动态功能连接。",
                )

            montage_name = str(provenance_info.get("montage_name") or "")
            effective_ref = str(provenance_info.get("analysis_reference") or "")
            source_id = str(
                getattr(getattr(prepared, "contract", None), "identity", None)
                or getattr(prepared, "source_identity", "")
                or ""
            )
            cache_key = self._build_cache_key(
                recording_id,
                source_id,
                roles_sig,
                montage_name,
                effective_ref,
                cortical_channels,
                request,
            )
            with self._cache_lock:
                if self._generation == gen:
                    cached = self._cache.get(cache_key)
                    if cached is not None:
                        self._cache.move_to_end(cache_key)
                        hit = cached[2].model_copy(deep=True)
                        hit.provenance["request_id"] = request_id
                        return hit

            sfreq = float(prepared.sfreq)
            total_samples = int(prepared.data.shape[0])
            min_samples, min_sec = min_window_duration_for_band(request.band, sfreq)
            if int(round(request.window_s * sfreq)) < min_samples:
                raise ConnectivityUnavailableError(
                    "INSUFFICIENT_WINDOW_DURATION",
                    f"{BAND_LABELS[request.band]} 至少需要 {min_sec:g} 秒窗长，以取得 {MIN_CLEAN_EPOCHS} 个互不重叠分段。",
                )
            grid = generate_sample_grid(
                start_s=request.start_s,
                end_s=request.end_s,
                total_samples=total_samples,
                sfreq_hz=sfreq,
                window_s=request.window_s,
                step_s=request.step_s,
            )

            selected_set = {c.casefold() for c in cortical_channels}
            reject_active = art_spec is not None and art_spec.policy == "reject"
            rejected_rel: list[tuple[int, int]] = []
            channel_rejected_rel: dict[str, list[tuple[int, int]]] = {}
            if reject_active:
                for seg in getattr(prepared, "artifact_intervals", ()) or ():
                    seg_chs = {str(c).casefold() for c in (getattr(seg, "channels", ()) or ())}
                    if seg_chs and not (seg_chs & selected_set):
                        continue
                    s = max(0, int(seg.start_sample))
                    e = min(total_samples, int(seg.end_sample))
                    if e > s:
                        if not seg_chs:
                            rejected_rel.append((s, e))
                        else:
                            for ch in seg_chs & selected_set:
                                channel_rejected_rel.setdefault(ch, []).append((s, e))

            artifact_limit_uv = None if reject_active else 300.0
            interval_view = prepared.data[grid.start_sample:grid.end_sample]

            def _yield_batch() -> None:
                nonlocal lease
                if lease is not None:
                    lease.release()
                    lease = None
                check_cancelled()
                if self._coordinator is not None:
                    lease = self._coordinator.acquire("batch", check_cancelled)

            records, ordered_chs = extract_windowed_connectivity(
                interval_view,
                sfreq,
                cortical_channels,
                grid,
                metric=request.metric,
                band=request.band,
                artifact_peak_uv=artifact_limit_uv,
                bad_intervals_samples=rejected_rel,
                channel_bad_intervals_samples=channel_rejected_rel,
                data_offset_sample=grid.start_sample,
                channel_indices=cortical_indices,
                batch_size=32,
                check_cancelled=check_cancelled,
                on_batch_boundary=_yield_batch,
            )
            clustering = cluster_connectivity_states(
                records,
                len(ordered_chs),
                state_count=request.state_count,
                standardize_edges=request.standardize_edges,
                random_seed=request.random_seed,
                effective_step_s=grid.effective_step_s,
                effective_window_s=grid.effective_window_s,
                repeat_count=request.repeat_count,
                check_cancelled=check_cancelled,
            )
        finally:
            if lease is not None:
                lease.release()

        warnings: list[str] = []
        if not any(spec is not None and spec.is_active for spec in (bad_spec, art_spec, rem_spec)):
            warnings.append("当前未启用坏导/坏段/ICA 清洗，伪迹可能影响动态连接状态聚类。")
        if clustering.coverage_ratio < 0.70:
            warnings.append(f"有效连接窗口覆盖率偏低 ({clustering.coverage_ratio * 100:.1f}%)，请谨慎解读状态占比。")

        response = build_dynamic_connectivity_response(
            recording_id=recording_id,
            request_id=request_id,
            implementation_version=IMPLEMENTATION_IDENTITY,
            source_identity=source_id or target_recording.source_sha256,
            montage_name=montage_name,
            effective_ref=effective_ref,
            sfreq=sfreq,
            total_samples=total_samples,
            cortical_channels=cortical_channels,
            excluded_non_cortical=excluded_non_cortical,
            request=request,
            grid=grid,
            records=records,
            clustering=clustering,
            warnings=warnings,
        )
        with self._cache_lock:
            if self._generation == gen:
                self._cache[cache_key] = (recording_id, gen, response.model_copy(deep=True))
                self._cache.move_to_end(cache_key)
                while len(self._cache) > self._max_cache_entries:
                    self._cache.popitem(last=False)
        return response
