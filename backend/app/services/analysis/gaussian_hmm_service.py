"""Service orchestration, compute coordination, and deep-copy caching for EEG Gaussian-HMM."""

from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from typing import Any, Callable

from app.models.gaussian_hmm import GaussianHmmAnalyzeRequest, GaussianHmmAnalyzeResponse
from app.scientific.contracts.preprocessing import (
    STANDARD_MONTAGE_NAME,
    ArtifactRejectionSpec,
    ArtifactRemovalSpec,
    BadChannelSpec,
    OfflinePreprocessingSpec,
    ScientificFilterSpec,
)
from app.scientific.primitives import (
    GAUSSIAN_HMM_ALGORITHM_VERSION,
    MIN_ENVELOPE_CHANNELS,
    NON_CORTICAL_CHANNEL_KEYS,
    GaussianHmmUnavailableError,
    canonical_channel_key,
    extract_band_envelope_bins,
    fit_gaussian_hmm,
    generate_envelope_bin_grid,
    prepare_envelope_topomap_geometry,
    validate_envelope_band_and_filter,
)
from app.services.analysis.connectivity_service import _is_single_electrode_formula
from app.services.analysis.gaussian_hmm_response import build_gaussian_hmm_response
from app.services.analysis.envelope_execution import EnvelopeAnalysisExecutionControl
from app.services.analysis.generation_bounded_cache import GenerationBoundedResponseCache
from app.services.recordings.electrode_locations import recording_map_coordinates, resolve_montage_2d_coordinates
from app.services.recordings.recording_channel_roles import (
    resolve_recording_roles,
    role_fingerprint,
    scientific_channel_names,
)

try:
    IMPLEMENTATION_IDENTITY = f"brain-platform-backend-{version('brain-platform-backend')}"
except PackageNotFoundError:
    IMPLEMENTATION_IDENTITY = "brain-platform-backend-0.1.0"


class GaussianHmmService:
    """Computes observation-space Gaussian-HMM with bounded cache and compute coordination."""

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
        self._cache = GenerationBoundedResponseCache[GaussianHmmAnalyzeResponse](max_cache_entries)

    def clear_caches(self) -> None:
        self._cache.clear()

    def invalidate_recording(self, recording_id: str) -> int:
        return self._cache.invalidate_recording(recording_id)

    @staticmethod
    def _build_cache_key(
        recording_id: str,
        source_identity: str,
        roles_sig: str,
        montage_name: str,
        effective_ref: str,
        ordered_channels: list[str],
        request: GaussianHmmAnalyzeRequest,
        electrode_geometry: dict[str, Any] | None,
    ) -> str:
        payload = json.dumps(
            {
                "algo": GAUSSIAN_HMM_ALGORITHM_VERSION,
                "impl": IMPLEMENTATION_IDENTITY,
                "rec": recording_id,
                "src": source_identity,
                "roles": roles_sig,
                "montage": montage_name,
                "ref": effective_ref,
                "channels": ordered_channels,
                "electrode_geometry": electrode_geometry,
                "req": request.model_dump(mode="json"),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    def analyze(
        self,
        recording_id: str,
        request: GaussianHmmAnalyzeRequest,
        *,
        request_id: str | None = None,
        check_cancelled: Callable[[], None] = lambda: None,
    ) -> GaussianHmmAnalyzeResponse:
        check_cancelled()
        gen = self._cache.snapshot_generation()
        recording = self._recordings.require_recording(recording_id)
        target_recording = (
            self._recordings.select_analysis_montage(recording, request.montage_id)
            if request.montage_id
            else recording
        )

        est_sfreq = getattr(target_recording, "sfreq", None)
        if est_sfreq is not None and float(est_sfreq) > 0.0:
            sfreq_val = float(est_sfreq)
            validate_envelope_band_and_filter(request.band, sfreq_val, request.low_hz, request.high_hz)
            est_samples = getattr(target_recording, "sample_count", None)
            if est_samples is None and getattr(target_recording, "duration_s", None) is not None:
                est_samples = int(round(float(target_recording.duration_s) * sfreq_val))
            if est_samples is not None and int(est_samples) > 0:
                generate_envelope_bin_grid(
                    start_s=request.start_s,
                    end_s=request.end_s,
                    total_samples=int(est_samples),
                    sfreq_hz=sfreq_val,
                    envelope_bin_ms=request.envelope_bin_ms,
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
        control = EnvelopeAnalysisExecutionControl(check_cancelled, request_id, self._coordinator)
        with control.batch_chunk_lease():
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
        channel_labels: dict[str, str] = {}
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
                channel_labels[ch_name] = str(formula.get("positive") or ch_name)
            else:
                channel_labels[ch_name] = ch_name
            cortical_indices.append(idx)
            cortical_channels.append(ch_name)

        if len(cortical_channels) < MIN_ENVELOPE_CHANNELS:
            raise GaussianHmmUnavailableError(
                "INSUFFICIENT_CORTICAL_CHANNELS",
                f"去除非皮层参考导联后不足 {MIN_ENVELOPE_CHANNELS} 个有效通道，无法拟合 Gaussian-HMM。",
            )

        montage_name = str(provenance_info.get("montage_name") or "")
        effective_ref = str(provenance_info.get("analysis_reference") or "")
        geometry = provenance_info.get("electrode_geometry")
        source_id = str(
            getattr(getattr(prepared, "contract", None), "identity", None)
            or getattr(prepared, "source_identity", "")
            or ""
        )
        cache_key = self._build_cache_key(
            recording_id, source_id, roles_sig, montage_name, effective_ref, cortical_channels, request, geometry,
        )
        hit = self._cache.get(cache_key, gen)
        if hit is not None:
            hit.provenance["request_id"] = request_id
            check_cancelled()
            return hit

        sfreq = float(prepared.sfreq)
        total_samples = int(prepared.data.shape[0])
        validate_envelope_band_and_filter(request.band, sfreq, request.low_hz, request.high_hz)
        grid = generate_envelope_bin_grid(
            start_s=request.start_s,
            end_s=request.end_s,
            total_samples=total_samples,
            sfreq_hz=sfreq,
            envelope_bin_ms=request.envelope_bin_ms,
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

        interval_view = prepared.data[grid.start_sample:grid.end_sample]
        feature_set = extract_band_envelope_bins(
            interval_view,
            sfreq,
            cortical_channels,
            grid,
            band=request.band,
            prep_low_hz=request.low_hz,
            prep_high_hz=request.high_hz,
            bad_intervals_samples=rejected_rel,
            channel_bad_intervals_samples=channel_rejected_rel,
            data_offset_sample=grid.start_sample,
            channel_indices=cortical_indices,
            check_cancelled=check_cancelled,
            batch_chunk_lease=control.batch_chunk_lease,
        )

        with control.batch_chunk_lease():
            map_positions: dict[str, object] = {}
            if geometry:
                projected = recording_map_coordinates(geometry, list(channel_labels.values()))
                map_positions = {lbl: {"status": "available", "x": xy[0], "y": xy[1]} for lbl, xy in projected.items()}
            topomap_geom = prepare_envelope_topomap_geometry(
                cortical_channels,
                channel_labels,
                map_positions,
                lambda: {} if geometry else resolve_montage_2d_coordinates(STANDARD_MONTAGE_NAME),
            )

        fit_result = fit_gaussian_hmm(
            feature_set,
            state_count=request.state_count,
            standardize_mode=request.standardize_mode,
            covariance_type=request.covariance_type,
            n_iter=request.n_iter,
            tol=request.tol,
            min_covar=request.min_covar,
            random_seed=request.random_seed,
            restart_count=request.restart_count,
            compute_candidate_k=request.compute_candidate_k,
            effective_bin_s=grid.effective_bin_s,
            topomap_geometry=topomap_geom,
            check_cancelled=check_cancelled,
            batch_chunk_lease=control.batch_chunk_lease,
        )
        check_cancelled()
        warnings: list[str] = []
        if not any(spec is not None and spec.is_active for spec in (bad_spec, art_spec, rem_spec)):
            warnings.append("当前未启用坏导/坏段/ICA 清洗，伪迹可能影响 Gaussian-HMM 状态估计。")
        if fit_result.coverage_ratio < 0.70:
            warnings.append(f"有效连续序列覆盖率偏低 ({fit_result.coverage_ratio * 100:.1f}%)，请谨慎解读状态占比与转移。")
        if fit_result.converged_restart_count < request.restart_count:
            warnings.append(f"仅 {fit_result.converged_restart_count}/{request.restart_count} 次重启收敛。")

        response = build_gaussian_hmm_response(
            recording_id=recording_id,
            request_id=request_id,
            implementation_version=IMPLEMENTATION_IDENTITY,
            source_identity=source_id or target_recording.source_sha256,
            montage_name=montage_name,
            effective_ref=effective_ref,
            electrode_geometry=geometry,
            sfreq=sfreq,
            total_samples=total_samples,
            cortical_channels=cortical_channels,
            excluded_non_cortical=excluded_non_cortical,
            request=request,
            grid=grid,
            feature_set=feature_set,
            fit_result=fit_result,
            warnings=warnings,
        )
        check_cancelled()
        cached_response = self._cache.copy_value(response)
        check_cancelled()
        self._cache.put_snapshot_if_current(cache_key, recording_id, gen, cached_response)
        check_cancelled()
        return response
