"""Pure scientific math primitives for A/B EEG comparison (B - A)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from app.scientific.contracts.analysis import FREQUENCY_BANDS_HZ
from .connectivity import canonical_channel_key
from .spectral import band_power


@dataclass(frozen=True)
class AlignedChannelPair:
    canonical_id: str
    label_a: str
    index_a: int
    label_b: str
    index_b: int


def align_canonical_channels(
    channels_a: Sequence[str],
    channels_b: Sequence[str],
    *,
    allow_subset: bool = False,
) -> tuple[list[AlignedChannelPair], str, list[str]]:
    """Align two channel lists by canonical electrode ID, preserving original indices."""
    map_a: dict[str, tuple[str, int]] = {}
    for idx, name in enumerate(channels_a):
        key = canonical_channel_key(name)
        if key in map_a:
            return [], "blocked", [f"A 侧存在重复规范通道身份：{key}"]
        map_a[key] = (str(name), idx)

    map_b: dict[str, tuple[str, int]] = {}
    for idx, name in enumerate(channels_b):
        key = canonical_channel_key(name)
        if key in map_b:
            return [], "blocked", [f"B 侧存在重复规范通道身份：{key}"]
        map_b[key] = (str(name), idx)

    keys_a = list(map_a.keys())
    keys_b = list(map_b.keys())
    set_a, set_b = set(keys_a), set(keys_b)
    if set_a == set_b:
        pairs = [AlignedChannelPair(k, map_a[k][0], map_a[k][1], map_b[k][0], map_b[k][1]) for k in keys_a]
        reasons = ["通道顺序已按规范电极身份重排对齐"] if keys_a != keys_b else []
        return pairs, "comparable", reasons

    missing_in_b = sorted(set_a - set_b)
    missing_in_a = sorted(set_b - set_a)
    if not allow_subset:
        return [], "blocked", [
            f"两侧电极集合不一致（A独有: {','.join(missing_in_b) or '无'}；B独有: {','.join(missing_in_a) or '无'}），默认禁止整图差值。"
        ]

    common = [k for k in keys_a if k in set_b]
    if not common:
        return [], "blocked", ["两侧无共同电极，无法比较。"]
    pairs = [AlignedChannelPair(k, map_a[k][0], map_a[k][1], map_b[k][0], map_b[k][1]) for k in common]
    return pairs, "warning", [f"已按共同 {len(common)} 导通道子集对齐（忽略非共同电极）。"]


# The RBP denominator is 1–40 Hz; never label a truncated band as full gamma.
_PSD_40_BANDS = tuple(b for b in FREQUENCY_BANDS_HZ if b[2] <= 40) + (("low_gamma", 30., 40.),)


def compare_psd_arrays(
    freqs_a: np.ndarray,
    psd_a_uv2_hz: np.ndarray,
    freqs_b: np.ndarray,
    psd_b_uv2_hz: np.ndarray,
    aligned: Sequence[AlignedChannelPair],
) -> tuple[str, list[str], list[dict[str, Any]], dict[str, Any]]:
    """Compute pointwise uV^2/Hz delta and integrated band absolute power delta (uV^2)."""
    if freqs_a.shape != freqs_b.shape or not np.allclose(freqs_a, freqs_b, atol=1e-6, rtol=1e-6):
        return "blocked", ["两侧 PSD 频率格不一致，禁止插值相减。"], [], {}
    if freqs_a.size < 2:
        return "blocked", ["有效频率点不足，无法计算 PSD 差值。"], [], {}

    rows: list[dict[str, Any]] = []
    left = psd_a_uv2_hz[:, [p.index_a for p in aligned]]
    right = psd_b_uv2_hz[:, [p.index_b for p in aligned]]
    valid = np.isfinite(left) & np.isfinite(right)
    count = valid.sum(axis=1)
    def paired_mean(values):
        return np.divide(np.where(valid, values, 0).sum(axis=1), count,
                         out=np.full(len(count), np.nan), where=count > 0)
    mean_curve_a = paired_mean(left)
    mean_curve_b = paired_mean(right)
    delta_curve = mean_curve_b - mean_curve_a

    for pair in aligned:
        col_a = psd_a_uv2_hz[:, pair.index_a]
        col_b = psd_b_uv2_hz[:, pair.index_b]
        for band_name, lo, hi in (FREQUENCY_BANDS_HZ if freqs_a[-1] >= 50 else _PSD_40_BANDS):
            mask = (freqs_a >= lo) & (freqs_a <= hi)
            if lo < freqs_a[0] or hi > freqs_a[-1] or int(np.count_nonzero(mask)) < 2 or not (np.all(np.isfinite(col_a[mask])) and np.all(np.isfinite(col_b[mask]))):
                rows.append({
                    "band": band_name, "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b,
                    "a": None, "b": None, "delta": None, "unit": "uV^2", "status": "blocked", "reason": "该频段缺少有效离散频点",
                })
                continue
            va = band_power(freqs_a, col_a, lo, hi)
            vb = band_power(freqs_b, col_b, lo, hi)
            rows.append({
                "band": band_name, "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b,
                "a": va, "b": vb, "delta": vb - va, "unit": "uV^2", "status": "comparable", "reason": "",
            })

    payload = {
        "freqs_hz": [float(v) for v in freqs_a],
        "mean_psd_a_uv2_hz": [None if not np.isfinite(v) else float(v) for v in mean_curve_a],
        "mean_psd_b_uv2_hz": [None if not np.isfinite(v) else float(v) for v in mean_curve_b],
        "mean_delta_uv2_hz": [None if not np.isfinite(v) else float(v) for v in delta_curve],
    }
    if not any(r["status"] == "comparable" for r in rows):
        return "blocked", ["全部频段缺少有效离散频点，无法计算 PSD 差值。"], rows, payload
    return "comparable", [], rows, payload


def compare_rbp_arrays(
    freqs_a: np.ndarray,
    psd_a_uv2_hz: np.ndarray,
    freqs_b: np.ndarray,
    psd_b_uv2_hz: np.ndarray,
    aligned: Sequence[AlignedChannelPair],

) -> tuple[str, list[str], list[dict[str, Any]], dict[str, Any]]:
    """Compute RBP percentage-point differences (pp) over identical total frequency range."""
    if freqs_a.shape != freqs_b.shape or not np.allclose(freqs_a, freqs_b, atol=1e-6, rtol=1e-6):
        return "blocked", ["两侧 RBP 频率格不一致，禁止相减。"], [], {}
    total_band = (1.0, 50.0)
    total_mask = (freqs_a >= total_band[0]) & (freqs_a <= total_band[1])
    if not freqs_a.size or freqs_a[0] > total_band[0] or freqs_a[-1] < total_band[1] or int(np.count_nonzero(total_mask)) < 2:
        return "blocked", ["总频域积分点数不足，无法计算相对带功率。"], [], {}

    rows: list[dict[str, Any]] = []
    for pair in aligned:
        ca, cb = psd_a_uv2_hz[:, pair.index_a], psd_b_uv2_hz[:, pair.index_b]
        powers = np.array([[band_power(f, col, lo, hi) for _,lo,hi in FREQUENCY_BANDS_HZ]
                           for f,col in ((freqs_a,ca),(freqs_b,cb))])
        tot_a, tot_b = powers.sum(axis=1)
        valid = np.isfinite(powers).all() and (powers >= 0).all() and min(tot_a,tot_b) > 0
        for idx,(band_name, lo, hi) in enumerate(FREQUENCY_BANDS_HZ):
            if not valid:
                rows.append({
                    "band": band_name, "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b,
                    "a": None, "b": None, "delta": None, "unit": "pp", "status": "blocked", "reason": "总功率分母无效",
                })
                continue
            pct_a = 100.0 * powers[0,idx] / tot_a
            pct_b = 100.0 * powers[1,idx] / tot_b
            rows.append({
                "band": band_name, "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b,
                "a": pct_a, "b": pct_b, "delta": pct_b - pct_a, "unit": "pp", "status": "comparable", "reason": "",
            })

    band_means: dict[str, dict[str, float | None]] = {}
    for band_name, _, _ in FREQUENCY_BANDS_HZ:
        vals = [r for r in rows if r["band"] == band_name and r["delta"] is not None]
        band_means[band_name] = {
            "a_pct": float(np.mean([r["a"] for r in vals])) if vals else None,
            "b_pct": float(np.mean([r["b"] for r in vals])) if vals else None,
            "delta_pp": float(np.mean([r["delta"] for r in vals])) if vals else None,
        }
    if not any(r["status"] == "comparable" for r in rows):
        return "blocked", ["全部通道缺少有效总功率分母，无法计算相对带功率。"], rows, {"band_means": band_means}
    return "comparable", [], rows, {"band_means": band_means}


def compare_specparam_results(
    resp_a: Any,
    resp_b: Any,
    aligned: Sequence[AlignedChannelPair],
) -> tuple[str, list[str], list[dict[str, Any]], dict[str, Any]]:
    """Compare Specparam aperiodic exponent and unambiguous single-peak per band."""
    if resp_a.aperiodic_mode != resp_b.aperiodic_mode:
        return "blocked", ["非周期模型模式（fixed/knee）不一致，禁止混比。"], [], {}
    if abs(resp_a.effective_freq_min_hz - resp_b.effective_freq_min_hz) > 1e-6 or abs(resp_a.effective_freq_max_hz - resp_b.effective_freq_max_hz) > 1e-6:
        return "blocked", ["Specparam 实际拟合频段不一致，禁止相减。"], [], {}

    ch_a = {c.channel: c for c in resp_a.channels}
    ch_b = {c.channel: c for c in resp_b.channels}
    rows: list[dict[str, Any]] = []
    for pair in aligned:
        ca, cb = ch_a.get(pair.label_a), ch_b.get(pair.label_b)
        exp_a = ca.exponent if ca and ca.success and ca.quality_status == "valid" and ca.exponent is not None else None
        exp_b = cb.exponent if cb and cb.success and cb.quality_status == "valid" and cb.exponent is not None else None
        exp_ok = exp_a is not None and exp_b is not None
        rows.append({
            "band": "aperiodic_exponent", "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b,
            "a": exp_a, "b": exp_b, "delta": (exp_b - exp_a) if exp_ok else None, "unit": "1/f_exp",
            "status": "comparable" if exp_ok else "blocked", "reason": "" if exp_ok else "某侧非周期拟合未通过质量门",
        })
        for band_name, lo, hi in FREQUENCY_BANDS_HZ:
            pa = [p for p in (ca.peaks if ca else []) if exp_ok and p.quality_status == "reliable" and lo <= p.center_freq_hz < hi]
            pb = [p for p in (cb.peaks if cb else []) if exp_ok and p.quality_status == "reliable" and lo <= p.center_freq_hz < hi]
            if len(pa) == 1 and len(pb) == 1:
                cf_a, cf_b = float(pa[0].center_freq_hz), float(pb[0].center_freq_hz)
                pw_a, pw_b = float(pa[0].power_log10), float(pb[0].power_log10)
                rows.append({"band": f"{band_name}_cf", "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b, "a": cf_a, "b": cf_b, "delta": cf_b - cf_a, "unit": "Hz", "status": "comparable", "reason": ""})
                rows.append({"band": f"{band_name}_pw", "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b, "a": pw_a, "b": pw_b, "delta": pw_b - pw_a, "unit": "log10_power", "status": "comparable", "reason": ""})
            else:
                reason = "无匹配周期峰" if (not pa or not pb) else "同频带存在多峰歧义"
                rows.append({"band": f"{band_name}_cf", "channel": pair.canonical_id, "idx_a": pair.index_a, "idx_b": pair.index_b, "a": None, "b": None, "delta": None, "unit": "Hz", "status": "blocked", "reason": reason})

    exp_deltas = [r["delta"] for r in rows if r["band"] == "aperiodic_exponent" and r["delta"] is not None]
    return "comparable", [], rows, {"mean_exponent_delta": float(np.mean(exp_deltas)) if exp_deltas else None}


def compare_connectivity_matrices(
    mat_a: Sequence[Sequence[float]],
    channels_a: Sequence[str],
    mat_b: Sequence[Sequence[float]],
    channels_b: Sequence[str],
    *,
    metric: str,
    band: str,
) -> tuple[str, list[str], list[dict[str, Any]], dict[str, Any]]:
    """Reorder full connectivity matrices by canonical channel ID and compute upper-triangle B-A."""
    aligned, status, reasons = align_canonical_channels(channels_a, channels_b, allow_subset=False)
    if status == "blocked":
        return "blocked", reasons, [], {}

    idx_a = [p.index_a for p in aligned]
    idx_b = [p.index_b for p in aligned]
    arr_a = np.asarray(mat_a, dtype=np.float64)[np.ix_(idx_a, idx_a)]
    arr_b = np.asarray(mat_b, dtype=np.float64)[np.ix_(idx_b, idx_b)]
    delta_mat = arr_b - arr_a

    rows: list[dict[str, Any]] = []
    n = len(aligned)
    for i in range(n):
        for j in range(i + 1, n):
            va, vb = float(arr_a[i, j]), float(arr_b[i, j])
            ok = np.isfinite(va) and np.isfinite(vb)
            rows.append({
                "band": band, "channel": f"{aligned[i].canonical_id}-{aligned[j].canonical_id}",
                "idx_a": i, "idx_b": j, "a": va if ok else None, "b": vb if ok else None,
                "delta": (vb - va) if ok else None, "unit": metric,
                "status": "comparable" if ok else "blocked", "reason": "" if ok else "无效边值",
            })

    finite_d = delta_mat[np.triu_indices(n, k=1)]
    finite_d = finite_d[np.isfinite(finite_d)]
    max_abs = float(np.max(np.abs(finite_d))) if finite_d.size else 0.0
    def nullable(matrix):
        return np.where(np.isfinite(matrix), matrix, None).tolist()
    payload = {
        "channels": [p.canonical_id for p in aligned],
        "matrix_a": nullable(arr_a),
        "matrix_b": nullable(arr_b),
        "delta_matrix": nullable(delta_mat),
        "max_abs_delta": max_abs,
    }
    if not finite_d.size:
        return "blocked", ["没有有效连接边"], rows, payload
    return status, reasons, rows, payload


def compare_source_localization_results(
    resp_a: Any,
    resp_b: Any,
) -> tuple[str, list[str], list[dict[str, Any]], dict[str, Any]]:
    """Compare same-template source-space RMS maps (B-A) and DK lobe LI differences."""
    pa, pb = resp_a.provenance, resp_b.provenance
    if pa is None or pb is None or not resp_a.available or not resp_b.available:
        return "blocked", ["某侧源定位结果不可用或缺少溯源信息。"], [], {}
    if pa.model_version != pb.model_version or pa.vertex_mapping_id != pb.vertex_mapping_id:
        return "blocked", ["模板模型版本或顶点映射身份不一致，禁止混减。"], [], {}
    if pa.effective_solver_reference != pb.effective_solver_reference or abs(pa.snr - pb.snr) > 1e-9:
        return "blocked", ["求解参考投影或正则参数 SNR 不一致。"], [], {}
    if pa.summary_mode != "rms" or pb.summary_mode != "rms" or not resp_a.summary_rms_values_f32_b64 or not resp_b.summary_rms_values_f32_b64:
        return "blocked", ["仅支持同模板整窗 RMS 结果对比，拒绝 RMS 与 Mean 混减。"], [], {}
    if abs(pa.low_hz - pb.low_hz) > 1e-6 or abs(pa.high_hz - pb.high_hz) > 1e-6:
        return "blocked", ["两侧源定位频段上下界不一致。"], [], {}

    for field in ("model_id", "surface_id", "asset_manifest_sha256", "algorithm_version", "depth", "loose",
                  "noise_cov_source", "unit", "effective_sfreq_hz"):
        if getattr(pa, field) != getattr(pb, field):
            return "blocked", [f"源定位参数不匹配：{field}"], [], {}
    if set(pa.effective_channels) != set(pb.effective_channels):
        return "blocked", ["求解通道不同"], [], {}
    vec_a = np.frombuffer(base64.b64decode(resp_a.summary_rms_values_f32_b64), dtype="<f4").astype(np.float64)
    vec_b = np.frombuffer(base64.b64decode(resp_b.summary_rms_values_f32_b64), dtype="<f4").astype(np.float64)
    if not vec_a.size or vec_a.shape != vec_b.shape or not (np.all(np.isfinite(vec_a)) and np.all(np.isfinite(vec_b))):
        return "blocked", ["源定位顶点向量长度不一致或包含非有限值。"], [], {}

    delta = vec_b - vec_a
    max_abs = float(np.max(np.abs(delta))) if delta.size else 0.0
    delta_b64 = base64.b64encode(np.ascontiguousarray(delta, dtype="<f4").tobytes()).decode("ascii")

    lobe_a = {item.lobe: item for item in (resp_a.dk_lobe_area_rms or [])}
    lobe_b = {item.lobe: item for item in (resp_b.dk_lobe_area_rms or [])}
    rows: list[dict[str, Any]] = []
    for lobe in ("frontal", "parietal", "temporal", "occipital"):
        la, lb = lobe_a.get(lobe), lobe_b.get(lobe)
        if la is None or lb is None:
            rows.append({"band": pa.frequency_band_id, "channel": f"{lobe}_li", "a": None, "b": None, "delta": None, "unit": "%", "status": "blocked", "reason": "缺少脑叶统计"})
            continue
        li_ok = la.li_percent is not None and lb.li_percent is not None
        rows.append({
            "band": pa.frequency_band_id, "channel": f"{lobe}_li",
            "a": la.li_percent, "b": lb.li_percent,
            "delta": (lb.li_percent - la.li_percent) if li_ok else None, "unit": "pp",
            "status": "comparable" if li_ok else "blocked", "reason": "" if li_ok else "分母无效",
        })
        rows.append({
            "band": pa.frequency_band_id, "channel": f"{lobe}_left",
            "a": float(la.left), "b": float(lb.left), "delta": float(lb.left) - float(la.left),
            "unit": "sLORETA_RMS", "status": "comparable", "reason": "",
        })
        rows.append({
            "band": pa.frequency_band_id, "channel": f"{lobe}_right",
            "a": float(la.right), "b": float(lb.right), "delta": float(lb.right) - float(la.right),
            "unit": "sLORETA_RMS", "status": "comparable", "reason": "",
        })

    payload = {
        "surface_id": pa.surface_id,
        "vertex_mapping_id": pa.vertex_mapping_id,
        "max_rms": float(max(vec_a.max(), vec_b.max())),
        "a_values_f32_b64": resp_a.summary_rms_values_f32_b64,
        "b_values_f32_b64": resp_b.summary_rms_values_f32_b64,
        "delta_values_f32_b64": delta_b64,
        "max_abs_delta": max_abs,
        "is_diverging": True,
        "lobe_rows": [r for r in rows if r["channel"].endswith("_li")],
    }
    return "comparable", [], rows, payload
