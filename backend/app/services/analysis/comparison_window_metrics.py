"""Shared frozen-window metrics. Welch arrays are frequency × channel."""
import hashlib
import numpy as np

from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ
from app.scientific.primitives import band_power, canonical_channel_key
from app.scientific.primitives import compare_source_localization_results
from .comparison_inputs import metric_request, selected_network, spectral_side, welch
from app.scientific.contracts.source_bands import SOURCE_LOCALIZATION_BAND_PRESETS
from .envelope_execution import EnvelopeAnalysisExecutionControl

SOURCE_KEYS = tuple(f"{lobe}_{field}" for lobe in ("frontal", "parietal", "temporal", "occipital")
                    for field in ("li", "left", "right"))


def band_bounds(side):
    if side.band == "custom":
        return side.custom_low_hz, side.custom_high_hz
    for name, lo, hi in FREQUENCY_BANDS_HZ:
        if name == side.band:
            return lo, hi
    if side.band in SOURCE_LOCALIZATION_BAND_PRESETS:
        return SOURCE_LOCALIZATION_BAND_PRESETS[side.band][:2]
    raise ValueError("必须明确选择频段")


def spectral_value(recordings, prep, side, metric, *, target=None, check=None):
    side = spectral_side(side, metric)
    lo, hi = band_bounds(side)
    if not side.low_hz <= lo < hi <= side.high_hz:
        raise ValueError("目标频段未被有效通带完整覆盖")
    f, p, names, evidence = welch(recordings, prep, side, target=target, check=check)
    if p.shape != (len(f), len(names)) or f[0] > lo or f[-1] < hi:
        raise ValueError("频谱轴或频带覆盖不完整")
    if metric == "psd":
        bins = (f >= lo) & (f <= hi)
        if not bins.any():
            raise ValueError("所选频段无频率格")
        value = np.mean(p[bins, :])
    else:
        total = sum(band_power(f, p.T, low, high) for _, low, high in FREQUENCY_BANDS_HZ)
        if not np.all(np.isfinite(total) & (total > 0)):
            raise ValueError("相对带功率分母无效")
        value = 100 * np.mean(band_power(f, p.T, lo, hi) / total)
    if not np.isfinite(value):
        raise ValueError("有效频谱不足")
    evidence.update(band_hz=[lo, hi], grid_sha256=hashlib.sha256(f.tobytes()).hexdigest())
    evidence["duration_s"] = min(evidence["finite_samples"]) / evidence["sfreq_hz"]
    return float(value), evidence


class WindowMetrics:
    """One baseline per comparison, one inverse solve per window."""
    def __init__(self, service, check):
        self.service = service
        self.check = check
        self.signatures = {}
        self.source = None

    def measure(self, metric, side, evidence):
        self.check()
        with self.service.metric_lease(metric, self.check, lane="batch"):
            return self._measure(metric, side, evidence)

    def _measure(self, metric, side, evidence):
        self.check()
        svc = self.service
        if metric in ("psd", "rbp"):
            value, ev = spectral_value(svc._recordings, svc._prep, side, metric, check=self.check)
            self._match(metric, ev["grid_sha256"])
            evidence[metric] = ev
            return {metric: value}
        req = metric_request(metric, side)
        if metric == "source_localization":
            result = svc._source_loc.analyze(side.recording_id, req, check_cancelled=self.check)
            status, reasons, rows, _ = compare_source_localization_results(self.source or result, result)
            if status == "blocked":
                raise ValueError("; ".join(reasons))
            self.source = self.source or result
            prov = result.provenance
            evidence[metric] = dict(model_version=prov.model_version, mapping=prov.vertex_mapping_id,
                                    manifest=prov.asset_manifest_sha256, samples=prov.summary_sample_count,
                                    duration_s=prov.effective_clean_duration_s)
            return {r["channel"]: r["b"] for r in rows if r["b"] is not None}
        if metric == "connectivity":
            result = svc._connectivity.compute_window(side.recording_id, req, execution_context=EnvelopeAnalysisExecutionControl(self.check))
            if result.band != side.band or result.metric != side.connectivity_metric:
                raise ValueError("连接参数与预检不一致")
            self._match(metric, (result.algorithm_version, result.sfreq_hz, result.band_range_hz, result.epoch_s))
            mat, _ = selected_network(result, side)
            value = np.mean(mat[np.triu_indices(len(mat), k=1)])
            evidence[metric] = dict(epochs=result.clean_epoch_count, metric=result.metric,
                                    duration_s=result.clean_epoch_count * result.epoch_s)
        else:
            result = svc._specparam.analyze(side.recording_id, req,
                execution_context=EnvelopeAnalysisExecutionControl(self.check, None, None))
            valid = {canonical_channel_key(c.channel): c.exponent for c in result.channels
                     if c.success and c.quality_status == "valid" and c.exponent is not None}
            keys = [canonical_channel_key(c) for c in side.channel_names]
            if not all(k in valid for k in keys):
                raise ValueError("Specparam 共同通道拟合质量不足")
            evidence[metric] = dict(duration_s=result.effective_duration_s)
            self._match(metric, (result.algorithm_version, result.sfreq_hz, result.effective_freq_min_hz, result.effective_freq_max_hz))
            value = np.mean([valid[k] for k in keys])
        if not np.isfinite(value):
            raise ValueError("有效指标不足")
        return {metric: float(value)}

    def _match(self, metric, signature):
        if self.signatures.setdefault(metric, signature) != signature:
            raise ValueError("实际算法版本、采样率或频率格不一致")
