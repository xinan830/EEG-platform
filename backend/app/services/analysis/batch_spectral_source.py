"""Shared batch spectral-source loader for dynamic multi-window algorithm execution."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field
import math
from typing import Any

import numpy as np

from app.algorithm_runtime.signal_source import SpectralSourceRequest
from app.core.provenance import implementation_version
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.contracts.types import TransformPaddingEvidence
from app.scientific.primitives import BatchAnnotatedSpectra, band_power, default_scientific_workers, estimate_annotated_spectra_batch
from app.services.analysis.analysis_input_validation import validate_recording_analysis_input
from app.services.analysis.spectrum_contract import FREQUENCY_BANDS, POWERLINE_NOTCH_Q, validate_spectrum_request

_TRANSFORM_PADDING_DICT = TransformPaddingEvidence().as_dict()
_WELCH_CONTRACT = {
    key: ANALYSIS_CONTRACT[key]
    for key in ("welch_segment_s", "welch_segment_overlap", "welch_step_s", "welch_window", "welch_scaling")
}
_UNITS_META = {"psd": "uV^2/Hz", "absolute_power": "uV^2", "relative_power": "ratio"}


@dataclass(frozen=True)
class BatchSpectralChunk:
    """One chunk of annotated PSDs with lightweight per-window evidence builder."""

    start_index: int
    stop_index: int
    freqs: np.ndarray
    psd: np.ndarray
    spectra: BatchAnnotatedSpectra
    channel_names: tuple[str, ...]
    _ch0_band_powers: dict[str, np.ndarray | None]
    _ch0_finite_full: np.ndarray
    _static_meta: dict[str, Any]
    _ch0_psd_uv_rows: list[list[float]] = field(init=False, repr=False)
    _total_segments_list: list[int] = field(init=False, repr=False)
    _clean_counts_list: list[list[int]] = field(init=False, repr=False)
    _valid_channels_list: list[list[bool]] = field(init=False, repr=False)
    _non_finite_counts_list: list[list[int]] = field(init=False, repr=False)
    _seg_gap_list: list[list[bool]] = field(init=False, repr=False)
    _full_gap_list: list[list[bool]] = field(init=False, repr=False)
    _ev_peak_list: list[list[float]] = field(init=False, repr=False)
    _win_peak_list: list[list[float]] = field(init=False, repr=False)
    _ch0_finite_list: list[bool] = field(init=False, repr=False)
    _ch0_band_lists: dict[str, list[float] | None] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_ch0_psd_uv_rows", (self.psd[:, 0] * 1e12).tolist())
        object.__setattr__(self, "_total_segments_list", self.spectra.total_segments.tolist())
        object.__setattr__(self, "_clean_counts_list", self.spectra.clean_counts.tolist())
        object.__setattr__(self, "_valid_channels_list", self.spectra.valid_channels.tolist())
        object.__setattr__(self, "_non_finite_counts_list", self.spectra.non_finite_counts.tolist())
        object.__setattr__(self, "_seg_gap_list", self.spectra.seg_gap_detected.tolist())
        object.__setattr__(self, "_full_gap_list", self.spectra.full_gap_detected.tolist())
        object.__setattr__(self, "_ev_peak_list", self.spectra.ev_peak_uv.tolist())
        object.__setattr__(self, "_win_peak_list", self.spectra.win_peak_uv.tolist())
        object.__setattr__(self, "_ch0_finite_list", self._ch0_finite_full.tolist())
        object.__setattr__(self, "_ch0_band_lists", {
            band: (vec.tolist() if vec is not None else None)
            for band, vec in self._ch0_band_powers.items()
        })

    def build_window_evidence(
        self, local_index: int, start_sample: int, end_sample: int,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, dict[str, Any]]]:
        """Build exact per-window source_quality, spectral_evidence, and channel_quality."""
        spectra = self.spectra
        meta = self._static_meta
        total_ep = self._total_segments_list[local_index]
        clean_counts = self._clean_counts_list[local_index]
        clean_min = min(clean_counts)
        clean_ratio = clean_min / total_ep

        all_reasons: list[str] = []
        channel_quality_by_name: dict[str, dict[str, Any]] = {}
        artifact_peak_uv = meta["artifact_peak_uv"]
        welch_meta = meta["welch_meta"]
        valid_row = self._valid_channels_list[local_index]
        non_finite_row = self._non_finite_counts_list[local_index]
        seg_gap_row = self._seg_gap_list[local_index]
        full_gap_row = self._full_gap_list[local_index]
        ev_peak_row = self._ev_peak_list[local_index]
        win_peak_row = self._win_peak_list[local_index]
        reasons_row = spectra.channel_reasons[local_index]

        for c, ch_name in enumerate(self.channel_names):
            ch_reasons = list(reasons_row[c])
            all_reasons.extend(ch_reasons)
            clean_ep = clean_counts[c]
            ch_ratio = clean_ep / total_ep
            non_finite_n = non_finite_row[c]
            seg_gap = seg_gap_row[c]
            full_gap = full_gap_row[c]
            ev_raw = ev_peak_row[c]
            ev_peak = ev_raw if math.isfinite(ev_raw) else None
            win_raw = win_peak_row[c]
            win_peak = win_raw if math.isfinite(win_raw) else None

            spec_evidence = {
                "schema_version": "spectral-window-evidence-v1",
                "welch": welch_meta,
                "gap": {"detected": seg_gap, "policy": "reject", "missing_samples": 0, "non_finite_samples": non_finite_n, "imputed": False},
                "transform_padding": _TRANSFORM_PADDING_DICT,
                "amplitude": {
                    "peak_uv": ev_peak,
                    "threshold_uv": artifact_peak_uv,
                    "exceeded_uv": max(0.0, ev_peak - artifact_peak_uv) if ev_peak is not None else None,
                    "exceeded": ev_peak is not None and ev_peak > artifact_peak_uv,
                },
            }
            if not valid_row[c]:
                channel_quality_by_name[ch_name] = {
                    "status": "unavailable",
                    "reasons": ch_reasons,
                    "gap": {"detected": full_gap, "policy": "reject", "missing_samples": 0, "non_finite_samples": non_finite_n, "imputed": False},
                    "peak_uv": win_peak,
                    "clean_segments": clean_ep,
                    "total_segments": total_ep,
                    "clean_ratio": ch_ratio,
                    "evidence": spec_evidence,
                }
                continue

            entry: dict[str, Any] = {
                "status": "warning" if ch_reasons else "clean",
                "reasons": ch_reasons,
                "peak_uv": win_peak,
                "clean_segments": clean_ep,
                "total_segments": total_ep,
                "clean_ratio": ch_ratio,
                "evidence": spec_evidence,
            }
            if full_gap:
                entry["gap"] = {"detected": True, "policy": "reject", "missing_samples": 0, "non_finite_samples": non_finite_n, "imputed": False}
            channel_quality_by_name[ch_name] = entry

        rejected_reasons = list(dict.fromkeys(all_reasons))
        source_quality = {
            "signal_quality": clean_ratio,
            "clean_epochs": clean_min,
            "total_epochs": total_ep,
            "gate_failed": None,
            "rejected_reasons": tuple(rejected_reasons),
        }

        ch0_finite = self._ch0_finite_list[local_index]
        ch0_psd_row = self._ch0_psd_uv_rows[local_index]
        ch0_psd_list = ch0_psd_row if ch0_finite else [v if math.isfinite(v) else None for v in ch0_psd_row]
        ch0_abs = {
            band: (vec[local_index] if vec is not None and ch0_finite else None)
            for band, vec in self._ch0_band_lists.items()
        }
        ch0_total = sum(v for v in ch0_abs.values() if v is not None)
        ch0_rel = {band: (val / ch0_total if val is not None and ch0_total > 0 else None) for band, val in ch0_abs.items()}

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
                            removal.get("application_validity"), start_sample, end_sample, list(self.channel_names),
                        ),
                    },
                },
            }

        typed_req = {**meta["typed_request_template"], "start_sample": int(start_sample), "end_sample": int(end_sample)}
        spectral_evidence = {
            "sfreq_hz": meta["sfreq_hz"],
            "analysis_reference": meta["analysis_reference"],
            "signal_source": meta["signal_source"],
            "algorithm_version": meta["algorithm_version"],
            "welch_contract": _WELCH_CONTRACT,
            "filter_contract": filter_contract,
            "filter_frequency_range_hz": meta["filter_range"],
            "output_frequency_range_hz": meta["output_range"],
            "units": _UNITS_META,
            "frequencies_hz": meta["frequencies_list"],
            "channels": list(self.channel_names),
            "psd_uV2_per_hz": ch0_psd_list,
            "band_power": ch0_abs,
            "relative_band_power": ch0_rel,
            "quality": {
                "policy": meta["quality_policy"],
                "by_channel": channel_quality_by_name,
                "clean_segments": clean_min,
                "total_segments": total_ep,
                "clean_ratio": clean_ratio,
                "gate_failed": None,
                "rejected_reasons": rejected_reasons,
            },
            "channel_quality": channel_quality_by_name,
            "typed_source_request": typed_req,
        }
        return source_quality, spectral_evidence, channel_quality_by_name


def iter_batch_annotated_spectra(
    context: Any,
    frame_bounds: Sequence[tuple[int, int]],
    *,
    channels: Sequence[str],
    filter_low_hz: float,
    filter_high_hz: float,
    output_low_hz: float,
    output_high_hz: float,
    notch_hz: float | None,
    quality_policy: str = "per_channel_annotation",
    chunk_windows: int = 512,
    chunk_workers: int = 1,
) -> Iterator[BatchSpectralChunk]:
    """Prepare continuous signal once and yield chunked annotated PSDs for dynamic runs."""
    if not frame_bounds:
        return
    if quality_policy != "per_channel_annotation":
        raise ValueError("Batch spectral source currently requires per_channel_annotation policy")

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
        quality_policy=quality_policy,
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
        "roles": list(resolved_names),
        "channel_order": list(resolved_names),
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
        "quality_policy": quality_policy,
    }
    static_meta: dict[str, Any] = {
        "sfreq_hz": float(prep_sfreq),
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
        "quality_policy": quality_policy,
        "has_removal_validity": bool(bounded_evidence and bounded_evidence.get("artifact_removal")),
        "typed_request_template": typed_template,
    }

    exec_ctx = context.execution_context
    check_cancelled = exec_ctx.check_cancelled if exec_ctx is not None else None
    workers = max(default_scientific_workers(), int(getattr(exec_ctx, "window_parallelism", 1)))
    lease_cm = exec_ctx.batch_chunk_lease if exec_ctx is not None and hasattr(exec_ctx, "batch_chunk_lease") else None

    out_mask: np.ndarray | None = None
    estimated_chunks = iter(estimate_annotated_spectra_batch(
        selected_data, prep_sfreq, frame_bounds,
        low_hz=est_low, high_hz=est_high, workers=workers, chunk_windows=chunk_windows,
        chunk_workers=chunk_workers, chunk_lease=lease_cm,
        check_cancelled=check_cancelled,
    ))
    for chunk_start, chunk_stop, spectra in estimated_chunks:
        if out_mask is None:
            out_mask = (spectra.freqs >= out_low) & (spectra.freqs <= out_high)
            if not np.any(out_mask):
                raise ValueError("请求的 PSD 频率范围没有可用频率点")
            static_meta["frequencies_list"] = spectra.freqs[out_mask].tolist()

        ch0_psd_full = spectra.psd[:, 0, :]
        ch0_finite = np.isfinite(ch0_psd_full).all(axis=1)
        ch0_bands: dict[str, np.ndarray | None] = {}
        for band, edges in FREQUENCY_BANDS.items():
            if edges[0] >= spectra.freqs[0] and edges[1] <= spectra.freqs[-1] and np.any(ch0_finite):
                vec = np.full(chunk_stop - chunk_start, np.nan, dtype=np.float64)
                vec[ch0_finite] = np.asarray(band_power(spectra.freqs, ch0_psd_full[ch0_finite], *edges), dtype=np.float64) * 1e12
                ch0_bands[band] = vec
            else:
                ch0_bands[band] = None

        out_freqs = spectra.freqs[out_mask]
        out_psd = spectra.psd[:, :, out_mask]
        chunk = BatchSpectralChunk(
            start_index=chunk_start,
            stop_index=chunk_stop,
            freqs=out_freqs,
            psd=out_psd,
            spectra=spectra,
            channel_names=resolved_names,
            _ch0_band_powers=ch0_bands,
            _ch0_finite_full=ch0_finite,
            _static_meta=static_meta,
        )
        yield chunk
