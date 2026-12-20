"""Shared strict-policy batch spectral-source loader for scalar series algorithms."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
import math
from typing import Any

import numpy as np

from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.contracts.types import TransformPaddingEvidence
from app.scientific.electrodes.roles import PosteriorRoiPlan, resolve_posterior_roi, synthesize_posterior_roi_signals
from app.scientific.primitives import (
    BatchStrictSpectra, SpectralEstimate, band_power, default_scientific_workers,
    estimate_strict_spectra_batch,
)
from app.scientific.quality import SpectralQualityGateError
from app.services.analysis.analysis_input_validation import validate_recording_analysis_input
from app.services.analysis.posterior_roi_source import _offline_role_matcher
from app.services.analysis.spectrum_contract import FREQUENCY_BANDS, POWERLINE_NOTCH_Q, validate_spectrum_request

_TRANSFORM_PADDING_DICT = TransformPaddingEvidence().as_dict()
_WELCH_CONTRACT = {
    key: ANALYSIS_CONTRACT[key]
    for key in ("welch_segment_s", "welch_segment_overlap", "welch_step_s", "welch_window", "welch_scaling")
}
_UNITS_META = {"psd": "uV^2/Hz", "absolute_power": "uV^2", "relative_power": "ratio"}


def resolve_batch_posterior_roi(context: Any, preferred_channel: str | None) -> PosteriorRoiPlan:
    """Resolve posterior ROI channel plan once per dynamic run."""
    return resolve_posterior_roi(
        context.channel_names,
        preferred_channel=preferred_channel,
        role_matcher=_offline_role_matcher(context),
    )


@dataclass(frozen=True)
class BatchStrictSpectralChunk:
    """One chunk of strict-policy PSDs with drop-in SpectralEstimate window construction."""

    start_index: int
    stop_index: int
    freqs: np.ndarray
    psd: np.ndarray
    spectra: BatchStrictSpectra
    channel_names: tuple[str, ...]
    posterior_roi_plan: PosteriorRoiPlan | None
    _ch0_band_powers: dict[str, np.ndarray | None]
    _ch0_finite_full: np.ndarray
    _static_meta: dict[str, Any]
    _ch0_psd_uv_rows: list[list[float]] = field(init=False, repr=False)
    _signal_quality_list: list[float] = field(init=False, repr=False)
    _clean_epochs_list: list[int] = field(init=False, repr=False)
    _total_epochs_list: list[int] = field(init=False, repr=False)
    _non_finite_list: list[int] = field(init=False, repr=False)
    _seg_gap_list: list[bool] = field(init=False, repr=False)
    _ev_peak_list: list[float] = field(init=False, repr=False)
    _ch0_finite_list: list[bool] = field(init=False, repr=False)
    _ch0_band_lists: dict[str, list[float] | None] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        is_roi_virtual = self.posterior_roi_plan is not None and self.posterior_roi_plan.virtual_oz_sources is not None
        if not is_roi_virtual:
            object.__setattr__(self, "_ch0_psd_uv_rows", (self.psd[:, 0] * 1e12).tolist())
            object.__setattr__(self, "_ch0_finite_list", self._ch0_finite_full.tolist())
            object.__setattr__(self, "_ch0_band_lists", {
                band: (vec.tolist() if vec is not None else None)
                for band, vec in self._ch0_band_powers.items()
            })
        else:
            object.__setattr__(self, "_ch0_psd_uv_rows", [])
            object.__setattr__(self, "_ch0_finite_list", [])
            object.__setattr__(self, "_ch0_band_lists", {})
        object.__setattr__(self, "_signal_quality_list", self.spectra.signal_quality.tolist())
        object.__setattr__(self, "_clean_epochs_list", self.spectra.clean_epochs.tolist())
        object.__setattr__(self, "_total_epochs_list", self.spectra.total_epochs.tolist())
        object.__setattr__(self, "_non_finite_list", self.spectra.non_finite_samples.tolist())
        object.__setattr__(self, "_seg_gap_list", self.spectra.seg_gap_detected.tolist())
        object.__setattr__(self, "_ev_peak_list", self.spectra.ev_peak_uv.tolist())

    def build_window_estimate(self, local_index: int, start_sample: int, end_sample: int) -> SpectralEstimate:
        """Build exact SpectralEstimate or raise SpectralQualityGateError for a window."""
        meta = self._static_meta
        clean_ep = self._clean_epochs_list[local_index]
        total_ep = self._total_epochs_list[local_index]
        sig_qual = self._signal_quality_list[local_index]
        gate_failed = self.spectra.gate_failed[local_index]
        reasons = self.spectra.rejected_reasons[local_index]
        ev_raw = self._ev_peak_list[local_index]
        ev_peak = ev_raw if math.isfinite(ev_raw) else None
        artifact_peak_uv = meta["artifact_peak_uv"]

        spec_ev = {
            "schema_version": "spectral-window-evidence-v1",
            "welch": meta["welch_meta"],
            "gap": {
                "detected": self._seg_gap_list[local_index],
                "policy": "reject",
                "missing_samples": 0,
                "non_finite_samples": self._non_finite_list[local_index],
                "imputed": False,
            },
            "transform_padding": _TRANSFORM_PADDING_DICT,
            "amplitude": {
                "peak_uv": ev_peak,
                "threshold_uv": artifact_peak_uv,
                "exceeded_uv": max(0.0, ev_peak - artifact_peak_uv) if ev_peak is not None else None,
                "exceeded": ev_peak is not None and ev_peak > artifact_peak_uv,
            },
        }
        filter_contract = meta["filter_contract"]
        if meta["has_removal_validity"]:
            from app.scientific.artifact_removal_validity import project_application_validity

            bounded = filter_contract["preprocessing"]
            removal = bounded["artifact_removal"]
            filter_contract = {
                **filter_contract,
                "preprocessing": {
                    **bounded,
                    "artifact_removal": {
                        **removal,
                        "application_validity": project_application_validity(
                            removal.get("application_validity"), start_sample, end_sample, list(meta["source_channel_names"]),
                        ),
                    },
                },
            }

        is_roi_virtual = self.posterior_roi_plan is not None and self.posterior_roi_plan.virtual_oz_sources is not None
        if gate_failed is not None:
            if is_roi_virtual:
                gate_ev = {
                    **spec_ev,
                    "preprocessing": filter_contract.get("preprocessing"),
                    "posterior_roi": meta["posterior_roi_dict"],
                }
            else:
                gate_ev = {**spec_ev, "preprocessing": filter_contract.get("preprocessing")}
            raise SpectralQualityGateError({
                "clean_segments": clean_ep,
                "total_segments": total_ep,
                "clean_ratio": sig_qual,
                "gate_failed": gate_failed,
                "rejected_reasons": list(reasons),
                "evidence": gate_ev,
            })

        if is_roi_virtual:
            evidence: dict[str, Any] = {
                "sfreq_hz": meta["sfreq_hz"],
                "channels": list(self.posterior_roi_plan.roi_channels),
                "source_channels": list(self.posterior_roi_plan.source_channels),
                "posterior_roi": meta["posterior_roi_dict"],
                "preprocessing": filter_contract.get("preprocessing"),
                "welch_contract": _WELCH_CONTRACT,
                "filter_contract": {
                    "bandpass_hz": filter_contract["bandpass_hz"],
                    "preprocessing_phase": "zero_phase",
                    "notch_hz": filter_contract["notch_hz"],
                    "preprocessing_scope": "configured_continuous_before_slice",
                },
                "units": {"psd": "V^2/Hz"},
                "quality": {
                    "policy": "strict",
                    "by_channel": {},
                    "clean_segments": clean_ep,
                    "total_segments": total_ep,
                    "clean_ratio": sig_qual,
                    "gate_failed": None,
                    "rejected_reasons": list(reasons),
                },
            }
            return SpectralEstimate(
                freqs=self.freqs, psd=self.psd[local_index], signal_quality=sig_qual,
                clean_epochs=clean_ep, total_epochs=total_ep, gate_failed=None,
                rejected_reasons=reasons, evidence=evidence,
            )

        ch0_abs = {band: (vec[local_index] if vec is not None else None) for band, vec in self._ch0_band_lists.items()}
        ch0_total = sum(v for v in ch0_abs.values() if v is not None)
        ch0_rel = {band: (val / ch0_total if val is not None and ch0_total > 0 else None) for band, val in ch0_abs.items()}
        typed_req = {**meta["typed_request_template"], "start_sample": int(start_sample), "end_sample": int(end_sample)}
        evidence = {
            "sfreq_hz": meta["sfreq_hz"], "analysis_reference": meta["analysis_reference"],
            "signal_source": meta["signal_source"], "algorithm_version": meta["algorithm_version"],
            "welch_contract": _WELCH_CONTRACT, "filter_contract": filter_contract,
            "filter_frequency_range_hz": meta["filter_range"], "output_frequency_range_hz": meta["output_range"],
            "units": _UNITS_META, "frequencies_hz": meta["frequencies_list"],
            "channels": list(self.channel_names), "psd_uV2_per_hz": self._ch0_psd_uv_rows[local_index],
            "band_power": ch0_abs, "relative_band_power": ch0_rel,
            "quality": {
                "policy": "strict", "by_channel": {},
                "clean_segments": clean_ep, "total_segments": total_ep,
                "clean_ratio": sig_qual, "gate_failed": None, "rejected_reasons": list(reasons),
            },
            "channel_quality": {}, "typed_source_request": typed_req,
        }
        if meta["posterior_roi_dict"] is not None:
            evidence["posterior_roi"] = meta["posterior_roi_dict"]
        return SpectralEstimate(
            freqs=self.freqs, psd=(self.psd[local_index] * 1e12) * 1e-12, signal_quality=sig_qual,
            clean_epochs=clean_ep, total_epochs=total_ep, gate_failed=None,
            rejected_reasons=reasons, evidence=evidence,
        )


def iter_batch_strict_spectra(
    context: Any,
    frame_bounds: Sequence[tuple[int, int]],
    *,
    channels: Sequence[str],
    filter_low_hz: float,
    filter_high_hz: float,
    output_low_hz: float,
    output_high_hz: float,
    notch_hz: float | None,
    roles: Sequence[str] | None = None,
    posterior_roi_plan: PosteriorRoiPlan | None = None,
    chunk_windows: int = 512,
) -> Iterator[BatchStrictSpectralChunk]:
    """Prepare continuous signal once and yield strict-policy chunked PSDs."""
    if not frame_bounds:
        return
    spectral_service = context._spectral_analysis
    recording = context._recording
    sfreq = float(context.sfreq_hz)
    f_low, f_high, out_low, out_high, _, _ = validate_spectrum_request(
        recording,
        start_s=0.0,
        window_s=max(float(ANALYSIS_CONTRACT["welch_segment_s"]), 4.0),
        low_hz=filter_low_hz,
        high_hz=filter_high_hz,
        notch_hz=notch_hz,
        filter_low_hz=filter_low_hz,
        filter_high_hz=filter_high_hz,
        output_low_hz=output_low_hz,
        output_high_hz=output_high_hz,
        quality_policy="strict",
    )
    extra = (
        {"bad_channel_spec": context._bad_channel_spec, "artifact_rejection_spec": context._artifact_rejection_spec,
         "artifact_removal_spec": context._artifact_removal_spec}
        if context._preprocessing is not None else {}
    )
    exec_ctx = context.execution_context
    lease_factory = getattr(exec_ctx, "batch_chunk_lease", None)
    with (lease_factory() if callable(lease_factory) else nullcontext()):
        filtered_all, prep_sfreq, names, bounded_evidence, _ = spectral_service._prepare_spectrum_source(
            recording,
            requested_start=0.0,
            window_s=float(context.duration_s),
            channels=list(channels),
            filter_low_hz=f_low,
            filter_high_hz=f_high,
            notch_hz=notch_hz,
            execution_context=exec_ctx,
            preprocessing_scope="configured_continuous_before_slice",
            bad_channel_spec=extra.get("bad_channel_spec"),
            artifact_rejection_spec=extra.get("artifact_rejection_spec"),
            artifact_removal_spec=extra.get("artifact_removal_spec"),
            _preprocessed=None,
        )
    available = {name.casefold(): name for name in names}
    requested_names = [available.get(item.casefold()) for item in channels]
    if any(item is None for item in requested_names):
        raise ValueError("频谱分析请求包含不存在的通道")
    resolved_names = tuple(item for item in requested_names if item is not None)
    indexes = [names.index(item) for item in resolved_names]
    selected_data = filtered_all if indexes == list(range(len(names))) else np.ascontiguousarray(filtered_all[:, indexes])
    validate_recording_analysis_input(
        len(filtered_all) / prep_sfreq, prep_sfreq, names, 0.0,
        max(e for _, e in frame_bounds) / prep_sfreq, list(resolved_names),
    )
    is_roi_virtual = posterior_roi_plan is not None and posterior_roi_plan.virtual_oz_sources is not None
    if is_roi_virtual:
        selected_data = synthesize_posterior_roi_signals(selected_data, list(resolved_names), posterior_roi_plan)
        output_names: tuple[str, ...] = tuple(posterior_roi_plan.roi_channels)
        est_low = min(f_low, out_low, 1.0)
        est_high = max(f_high, out_high, 30.0)
    else:
        output_names = resolved_names
        band_floor = min(edge[0] for edge in FREQUENCY_BANDS.values())
        band_ceiling = max(edge[1] for edge in FREQUENCY_BANDS.values())
        est_low = min(f_low, out_low, band_floor)
        est_high = max(f_high, out_high, band_ceiling)

    provenance = spectral_service.recordings.analysis_signal_provenance(recording)
    montage_id, montage_fp = context.signal_source_identity()
    segment_samples = int(round(float(ANALYSIS_CONTRACT["welch_segment_s"]) * prep_sfreq))
    overlap = float(ANALYSIS_CONTRACT["welch_segment_overlap"])
    welch_meta = {
        "segment_s": float(ANALYSIS_CONTRACT["welch_segment_s"]),
        "segment_samples": segment_samples,
        "overlap_fraction": overlap,
        "overlap_samples": int(round(segment_samples * overlap)),
        "step_s": float(ANALYSIS_CONTRACT["welch_step_s"]),
        "window": str(ANALYSIS_CONTRACT["welch_window"]),
        "scaling": str(ANALYSIS_CONTRACT["welch_scaling"]),
    }
    filter_contract = {
        **{key: ANALYSIS_CONTRACT[key] for key in ("bandpass_type", "bandpass_prototype_order", "bandpass_hz", "preprocessing_phase", "filter_form")},
        "bandpass_hz": [f_low, f_high],
        "notch_hz": notch_hz,
        "notch_quality_factor": POWERLINE_NOTCH_Q if notch_hz is not None else None,
        "preprocessing_scope": "configured_continuous_before_slice",
        "preprocessing": bounded_evidence,
    }
    typed_template = {
        "roles": list(roles) if roles is not None else list(output_names),
        "channel_order": list(output_names),
        "sfreq_hz": sfreq,
        "signal_input_unit": "V",
        "service_density_unit": "uV^2/Hz",
        "algorithm_density_unit": "V^2/Hz",
        "montage_id": montage_id,
        "montage_fingerprint": montage_fp,
        "preprocessing_scope": "configured_continuous_before_slice",
        "filter_low_hz": float(f_low),
        "filter_high_hz": float(f_high),
        "output_low_hz": float(out_low),
        "output_high_hz": float(out_high),
        "notch_hz": notch_hz,
        "representation": "spectrum",
        "quality_policy": "strict",
    }
    static_meta: dict[str, Any] = {
        "sfreq_hz": float(prep_sfreq),
        "source_channel_names": resolved_names,
        "analysis_reference": provenance["analysis_reference"],
        "signal_source": provenance,
        "algorithm_version": (
            bounded_evidence.get("algorithm_version", ANALYSIS_CONTRACT["algorithm_version"])
            if bounded_evidence is not None else ANALYSIS_CONTRACT["algorithm_version"]
        ),
        "filter_contract": filter_contract,
        "filter_range": {"low_hz": f_low, "high_hz": f_high},
        "output_range": {"low_hz": out_low, "high_hz": out_high},
        "welch_meta": welch_meta,
        "artifact_peak_uv": float(ANALYSIS_CONTRACT["artifact_peak_uv"]),
        "has_removal_validity": bool(bounded_evidence and bounded_evidence.get("artifact_removal")),
        "typed_request_template": typed_template,
        "posterior_roi_dict": posterior_roi_plan.to_evidence() if posterior_roi_plan is not None else None,
    }

    exec_ctx = context.execution_context
    check_cancelled = exec_ctx.check_cancelled if exec_ctx is not None else None
    workers = max(default_scientific_workers(), int(getattr(exec_ctx, "window_parallelism", 1)))
    lease_cm = exec_ctx.batch_chunk_lease if exec_ctx is not None and hasattr(exec_ctx, "batch_chunk_lease") else None

    out_mask: np.ndarray | None = None
    estimated_chunks = iter(estimate_strict_spectra_batch(
        selected_data, prep_sfreq, frame_bounds,
        low_hz=est_low, high_hz=est_high, workers=workers, chunk_windows=chunk_windows,
        check_cancelled=check_cancelled,
    ))
    while True:
        with (lease_cm() if lease_cm is not None else nullcontext()):
            try:
                chunk_start, chunk_stop, spectra = next(estimated_chunks)
            except StopIteration:
                break
            if out_mask is None:
                out_mask = (spectra.freqs >= out_low) & (spectra.freqs <= out_high)
                if not np.any(out_mask):
                    raise ValueError("请求的 PSD 频率范围没有可用频率点")
                static_meta["frequencies_list"] = spectra.freqs[out_mask].tolist()

            ch0_bands: dict[str, np.ndarray | None] = {}
            ch0_finite = np.isfinite(spectra.psd[:, 0, :]).all(axis=1)
            if not is_roi_virtual:
                ch0_psd_full = spectra.psd[:, 0, :]
                for band, edges in FREQUENCY_BANDS.items():
                    if edges[0] >= spectra.freqs[0] and edges[1] <= spectra.freqs[-1] and np.any(ch0_finite):
                        vec = np.full(chunk_stop - chunk_start, np.nan, dtype=np.float64)
                        vec[ch0_finite] = np.asarray(band_power(spectra.freqs, ch0_psd_full[ch0_finite], *edges), dtype=np.float64) * 1e12
                        ch0_bands[band] = vec
                    else:
                        ch0_bands[band] = None

            out_freqs = spectra.freqs[out_mask]
            out_psd = spectra.psd[:, :, out_mask]
            chunk = BatchStrictSpectralChunk(
                start_index=chunk_start,
                stop_index=chunk_stop,
                freqs=out_freqs,
                psd=out_psd,
                spectra=spectra,
                channel_names=output_names,
                posterior_roi_plan=posterior_roi_plan,
                _ch0_band_powers=ch0_bands,
                _ch0_finite_full=ch0_finite,
                _static_meta=static_meta,
            )
        yield chunk
