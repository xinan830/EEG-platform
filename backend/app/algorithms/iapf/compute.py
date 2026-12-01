from __future__ import annotations

from typing import Any

from app.algorithm_runtime.contracts import AlgorithmFailure
from app.algorithms.iapf.diagnostics import IapfAlgorithmResult
from .official import IAPFEstimate, estimate_iapf


def compute_iapf(
    spectrum: Any,
    *,
    channel: str,
    requested_range: dict[str, float],
    actual_range: dict[str, float] | None = None,
    include_diagnostics: bool = True,
    roi_info: dict[str, Any] | None = None,
) -> IapfAlgorithmResult:
    source_quality = {
        key: value for key, value in {
            "clean_segments": getattr(spectrum, "clean_epochs", None),
            "total_segments": getattr(spectrum, "total_epochs", None),
            "clean_ratio": getattr(spectrum, "signal_quality", None),
            "gate_failed": getattr(spectrum, "gate_failed", None),
            "rejected_reasons": list(getattr(spectrum, "rejected_reasons", [])),
        }.items() if value is not None
    }
    source_quality["gate_failed"] = getattr(spectrum, "gate_failed", None)
    estimate: IAPFEstimate = estimate_iapf(
        spectrum, channel=channel, requested_range=requested_range,
        actual_range=actual_range, include_diagnostics=include_diagnostics,
        roi_info=roi_info,
    )
    spectral_evidence = dict(getattr(spectrum, "evidence", {}))
    extension = estimate.evidence()
    quality_gate_failed = getattr(spectrum, "gate_failed", None)
    failure = None
    if estimate.value is None:
        failure = AlgorithmFailure(
            code="PSD_QUALITY_GATE_FAILED" if quality_gate_failed else "IAPF_UNAVAILABLE",
            message="当前分析窗口未通过 PSD 质量门" if quality_gate_failed else "当前分析窗口无法得到有效 IAPF",
            detail={"reason": estimate.gate_failed or quality_gate_failed,
                    "model_r2": estimate.model_r2, "model_mae_log10": estimate.model_error},
        )
    evidence: dict[str, Any] = {
        "source_quality": source_quality,
        "spectral_evidence": spectral_evidence,
        "extensions": {"iapf_evidence": extension},
    }
    if estimate.value is not None:
        evidence["calculation_trace"] = {
            "formula": "3–30 Hz specparam 联合拟合；在 7–13 Hz 采用 Gaussian Peak 或 CoG",
            "inputs": [
                {"label": "峰值频率", "value": estimate.peak_hz, "unit": "Hz"},
                {"label": "峰值来源", "text": estimate.source},
                {"label": "重心频率", "value": estimate.cog, "unit": "Hz"},
            ],
        }
    return IapfAlgorithmResult(
        value=estimate.value, unit="Hz", channel=channel,
        requested_range=requested_range, actual_range=actual_range,
        quality=("gate_failed" if quality_gate_failed else "clean" if estimate.value is not None else "unavailable"),
        failure=failure, evidence=evidence, fit_diagnostics=estimate.fit_diagnostics,
    )
