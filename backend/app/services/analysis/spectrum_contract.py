"""Validate PSD bounds and project scientific spectra (V²/Hz) into API units."""

from typing import Any
import numpy as np

from app.core.provenance import implementation_version
from app.models.recording import RecordingSummary
from app.scientific.contracts.analysis import ANALYSIS_CONTRACT
from app.scientific.primitives import ScientificSpectralGateway
from app.scientific.quality import SpectralQualityGateError


FREQUENCY_BANDS = {
    "delta": (1.0, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0),
    "beta": (13.0, 30.0),
}
POWERLINE_NOTCH_HZ = float(ANALYSIS_CONTRACT["notch_hz"])
POWERLINE_NOTCH_Q = float(ANALYSIS_CONTRACT["notch_quality_factor"])


def configured_provenance(payload: dict[str, object], *, mode: str, requested_time: dict[str, float], actual_start: float, actual_end: float, config_hash: str, quality: dict[str, object]) -> dict[str, object]:
    frequencies = list(payload["frequencies_hz"])
    welch_source = payload.get("welch_contract")
    if isinstance(welch_source, dict):
        welch = {
            "segment_s": welch_source.get("welch_segment_s"), "window": welch_source.get("welch_window"),
            "overlap_fraction": welch_source.get("welch_segment_overlap"), "step_s": welch_source.get("welch_step_s"),
        }
        filter_contract = payload.get("filter_contract")
    else:
        welch = {"segment_s": payload.get("segment_s"), "window": "hann", "overlap_fraction": None, "step_s": payload.get("step_s")}
        bounds = payload["filter_frequency_range_hz"]
        filter_contract = {
            "bandpass_hz": [bounds["low_hz"], bounds["high_hz"]],
            "preprocessing_phase": "zero_phase", "notch_hz": payload["notch_hz"],
            "preprocessing_scope": (payload["preprocessing"].get("scope", "bounded_window_with_finite_context") if isinstance(payload.get("preprocessing"), dict) else "bounded_window_with_finite_context"),
            "preprocessing": payload["preprocessing"],
        }
    return {
        "contract_version": "analysis-provenance-v1", "status": "completed", "analysis_type": mode,
        "definition_version": None, "scientific_algorithm_version": payload.get("analysis_algorithm_version", payload.get("baseline_algorithm_version", payload.get("algorithm_version"))),
        "implementation_version": implementation_version(), "config_sha256": config_hash, "mode": mode,
        "requested_range": requested_time, "actual_range": {"start_s": actual_start, "end_s": actual_end},
        "channel": list(payload["channels"])[0] if payload["channels"] else None,
        "channel_mapping": {"channels": list(payload["channels"]), "signal_source": payload.get("signal_source")}, "analysis_reference": payload.get("analysis_reference"),
        "sfreq_hz": payload.get("sfreq_hz"), "filter": filter_contract, "welch": welch,
        "frequency": {"low_hz": frequencies[0] if frequencies else None, "high_hz": frequencies[-1] if frequencies else None, "point_count": len(frequencies)},
        "quality": quality, "extensions": [],
    }


def validate_spectrum_request(
    recording: RecordingSummary,
    *,
    start_s: float,
    window_s: float,
    low_hz: float,
    high_hz: float,
    notch_hz: float | None,
    filter_low_hz: float | None,
    filter_high_hz: float | None,
    output_low_hz: float | None,
    output_high_hz: float | None,
    quality_policy: str,
) -> tuple[float, float, float, float, float, float]:
    if quality_policy not in {"strict", "per_channel_annotation"}:
        raise ValueError("Unsupported spectrum quality policy")
    resolved_filter_low = float(low_hz if filter_low_hz is None else filter_low_hz)
    resolved_filter_high = float(high_hz if filter_high_hz is None else filter_high_hz)
    resolved_output_low = float(resolved_filter_low if output_low_hz is None else output_low_hz)
    resolved_output_high = float(resolved_filter_high if output_high_hz is None else output_high_hz)
    if (not all(np.isfinite(value) for value in (
            resolved_filter_low, resolved_filter_high, resolved_output_low, resolved_output_high))
            or resolved_filter_low <= 0.0 or resolved_filter_high <= resolved_filter_low
            or resolved_output_low < 0.0 or resolved_output_high <= resolved_output_low):
        raise ValueError("PSD 频率范围无效")
    requested_start = float(start_s)
    requested_end = requested_start + float(window_s)
    # Filtering is part of the scientific contract. Never reuse a 1-30 Hz
    # preprocessed signal for a requested 0.5-50 Hz PSD (or vice versa).
    if notch_hz is not None and float(notch_hz) not in (50.0, 60.0):
        raise ValueError("陷波仅支持关闭、50Hz 或 60Hz")
    metadata_sfreq = getattr(recording, "sfreq", None)
    if metadata_sfreq is not None:
        nyquist_hz = float(metadata_sfreq) / 2.0
        if resolved_filter_high >= nyquist_hz or resolved_output_high >= nyquist_hz:
            raise ValueError(f"PSD 最高频率必须低于奈奎斯特频率（{nyquist_hz:g}Hz）")
        if notch_hz is not None and float(notch_hz) >= nyquist_hz:
            raise ValueError(f"陷波频率必须低于奈奎斯特频率（{nyquist_hz:g}Hz）")
    return (
        resolved_filter_low, resolved_filter_high,
        resolved_output_low, resolved_output_high,
        requested_start, requested_end,
    )


def build_spectrum_response(
    spectral_gateway: ScientificSpectralGateway,
    recordings: Any,
    recording: RecordingSummary,
    *,
    window: np.ndarray,
    sfreq: float,
    actual_start: float,
    requested_names: list[str],
    spectrum: Any,
    filter_low_hz: float,
    filter_high_hz: float,
    output_low_hz: float,
    output_high_hz: float,
    notch_hz: float | None,
    preprocessing_scope: str,
    quality_policy: str,
    include_welch_segments: bool,
    bounded_evidence: dict[str, object] | None,
) -> dict[str, object]:
    if spectrum.gate_failed:
        raise SpectralQualityGateError({
            "clean_segments": spectrum.clean_epochs,
            "total_segments": spectrum.total_epochs,
            "clean_ratio": spectrum.signal_quality,
            "gate_failed": spectrum.gate_failed,
            "rejected_reasons": list(spectrum.rejected_reasons),
            "evidence": {**spectrum.evidence, "preprocessing": bounded_evidence},
        })
    psd_uv = spectrum.psd * 1e12
    finite_channels = np.isfinite(spectrum.psd).all(axis=1)
    band_vectors: dict[str, np.ndarray | None] = {}
    for band, edges in FREQUENCY_BANDS.items():
        if edges[0] >= spectrum.freqs[0] and edges[1] <= spectrum.freqs[-1] and np.any(finite_channels):
            integrated = np.full(len(requested_names), np.nan, dtype=np.float64)
            integrated[finite_channels] = np.asarray(
                spectral_gateway.integrate_band(spectrum.freqs, spectrum.psd[finite_channels], *edges),
                dtype=np.float64,
            ) * 1e12
            band_vectors[band] = integrated
        else:
            band_vectors[band] = None
    absolute = {
        name: {
            band: (float(vec[index]) if vec is not None and finite_channels[index] else None)
            for band, vec in band_vectors.items()
        }
        for index, name in enumerate(requested_names)
    }
    relative = {
        name: {
            band: value / total if value is not None and total > 0 else None
            for band, value in values.items()
        }
        for name, values in absolute.items()
        for total in [sum(value for value in values.values() if value is not None)]
    }
    mask = (spectrum.freqs >= output_low_hz) & (spectrum.freqs <= output_high_hz)
    if not np.any(mask):
        raise ValueError("请求的 PSD 频率范围没有可用频率点")
    frequencies = spectrum.freqs[mask]
    psd_values = psd_uv[:, mask]
    provenance = recordings.analysis_signal_provenance(recording)
    result: dict[str, object] = {
        "recording_id": recording.id,
        "window_start_s": actual_start,
        "window_duration_s": len(window) / sfreq,
        "sfreq_hz": sfreq,
        "channels": requested_names,
        "analysis_reference": provenance["analysis_reference"],
        "signal_source": provenance,
        "algorithm_version": (
            bounded_evidence.get("algorithm_version", ANALYSIS_CONTRACT["algorithm_version"])
            if bounded_evidence is not None else ANALYSIS_CONTRACT["algorithm_version"]
        ),
        "filter_contract": {**{key: ANALYSIS_CONTRACT[key] for key in (
            "bandpass_type", "bandpass_prototype_order", "bandpass_hz", "preprocessing_phase", "filter_form",
        )}, "bandpass_hz": [filter_low_hz, filter_high_hz], "notch_hz": notch_hz,
        "notch_quality_factor": POWERLINE_NOTCH_Q if notch_hz is not None else None,
        "preprocessing_scope": preprocessing_scope,
        "preprocessing": bounded_evidence,
        },
        "welch_contract": {key: ANALYSIS_CONTRACT[key] for key in (
            "welch_segment_s", "welch_segment_overlap", "welch_step_s", "welch_window", "welch_scaling",
        )},
        "units": {"psd": "uV^2/Hz", "absolute_power": "uV^2", "relative_power": "ratio"},
        "frequencies_hz": frequencies.tolist(),
        "psd": {
            name: (psd_values[index].tolist() if finite_channels[index]
                   else [float(value) if np.isfinite(value) else None for value in psd_values[index]])
            for index, name in enumerate(requested_names)
        },
        "frequency_range_hz": {"low_hz": output_low_hz, "high_hz": output_high_hz},
        "filter_frequency_range_hz": {"low_hz": filter_low_hz, "high_hz": filter_high_hz},
        "band_power": absolute,
        "relative_band_power": relative,
        "quality": {
            "policy": quality_policy,
            "by_channel": dict(zip(requested_names, spectrum.evidence.get("channel_quality", []))),
            "clean_segments": spectrum.clean_epochs,
            "total_segments": spectrum.total_epochs,
            "clean_ratio": spectrum.signal_quality,
            "gate_failed": spectrum.gate_failed,
            "rejected_reasons": list(spectrum.rejected_reasons),
        },
    }
    if include_welch_segments and spectrum.welch_segments_psd is not None:
        result["welch_segments"] = {
            "offsets_s": list(spectrum.welch_segment_offsets_s),
            "psd_uV2_per_hz": (spectrum.welch_segments_psd[:, :, mask] * 1e12).tolist(),
        }
    return result
