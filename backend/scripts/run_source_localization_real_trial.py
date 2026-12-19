"""Real-recording pre-release trial and perturbation-isolation audit for template EEG source localization."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

import numpy as np
import pyedflib

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.models.source_localization import SourceLocalizationRequest
from app.scientific.primitives.source_forward_inverse import (
    DEFAULT_DEPTH,
    DEFAULT_LOOSE,
    DEFAULT_SNR,
    SOURCE_LOCALIZATION_ALGORITHM_VERSION,
    SOURCE_MODEL_ID,
    canonicalize_template_sensor_name,
    _build_template_forward_operator_unchecked,
    _solve_template_sloreta_unchecked,
)
from app.scientific.primitives.source_geometry import STANDARD_19_EEG_CHANNELS
from app.scientific.primitives.source_localization_gate import inspect_offline_source_model_assets
from app.services.analysis.source_localization_service import SourceLocalizationService
from app.services.preprocessing.offline_scientific_preprocessing import OfflineScientificPreprocessingService
from app.services.recordings.recordings import RecordingService

DEFAULT_EDF = REPO_ROOT / "storage" / "recordings" / "44657d6655344a08933355b654a2dd63.edf"
ASSET_DIR = BACKEND_ROOT / "app" / "assets" / "source_model"
REPORT_PATH = REPO_ROOT / "docs" / "verification" / "source-localization-phase6-2026-12-15.md"


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
_KERNEL32.GetCurrentProcess.argtypes = []
_KERNEL32.GetCurrentProcess.restype = wintypes.HANDLE

_PSAPI = ctypes.WinDLL("psapi", use_last_error=True)
_PSAPI.GetProcessMemoryInfo.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
    wintypes.DWORD,
]
_PSAPI.GetProcessMemoryInfo.restype = wintypes.BOOL


def _rss_mb() -> tuple[float, float]:
    """Return (working_set_mb, peak_working_set_mb) on Win64; fail loudly if unavailable."""
    pmc = _PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    proc = _KERNEL32.GetCurrentProcess()
    if not _PSAPI.GetProcessMemoryInfo(proc, ctypes.byref(pmc), pmc.cb):
        err = ctypes.get_last_error()
        raise RuntimeError(f"GetProcessMemoryInfo failed with Win32 error {err}")
    mib = 1024.0 * 1024.0
    return pmc.WorkingSetSize / mib, pmc.PeakWorkingSetSize / mib


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _inspect_edf_metadata(path: Path) -> tuple[float, list[str], dict[str, str]]:
    with pyedflib.EdfReader(str(path)) as reader:
        labels = [str(c).strip() for c in reader.getSignalLabels()]
        sfreqs = [float(reader.getSampleFrequency(i)) for i in range(len(labels))]
        dims = [str(reader.getPhysicalDimension(i)).strip() for i in range(len(labels))]
    if not labels or len(set(sfreqs)) != 1:
        raise ValueError(f"EDF channels do not share a uniform sampling rate: {set(sfreqs)}")
    supported_dims = {"uv", "µv", "mv", "v"}
    unknown = {labels[i]: dims[i] for i, d in enumerate(dims) if d.lower() not in supported_dims}
    if unknown:
        raise ValueError(f"Unsupported physical units in EDF: {unknown}")
    return sfreqs[0], labels, dict(zip(labels, dims))


def _build_montage_snapshots(labels: list[str], channel_types: tuple[str, ...]) -> dict[str, str]:
    """Build real registered REF and AVG montage snapshots matching RecordingImportService."""
    eeg_items = [(i, ch) for i, (ch, ctype) in enumerate(zip(labels, channel_types, strict=True)) if ctype.casefold() == "eeg"]
    ch_cfg_obj = {
        "Id": "channel-config",
        "DeviceSignature": "template-layout",
        "HardwareReferenceElectrodeLocation": "REF",
        "HardwareGroundElectrodeLocation": "GND",
        "Channels": [
            {"NativeChannelIndex": i, "ElectrodeLabel": ch, "ExpectedKind": 2, "IsSelectedForDisplay": True, "DisplayOrder": order}
            for order, (i, ch) in enumerate(eeg_items)
        ],
    }
    ch_cfg = json.dumps(ch_cfg_obj)
    col_map = json.dumps([{"source_column": i, "native_channel_index": i} for i, _ in eeg_items])
    cortical_labels = [ch for _, ch in eeg_items if canonicalize_template_sensor_name(ch)]
    if len({canonicalize_template_sensor_name(ch) for ch in cortical_labels}) != len(cortical_labels):
        raise ValueError("平均参考存在重复的标准电极或新旧命名别名")
    ref_prof = {
        "Id": "trial-ref", "Name": "硬件参考 (REF)", "Revision": 1,
        "DeviceSignature": "template-layout",
        "ChannelConfigurationSnapshot": ch_cfg_obj,
        "AverageReferenceLabels": [],
        "DerivedChannels": [
            {"Name": f"{ch}-REF", "PositiveLabel": ch, "NegativeKind": 0, "NegativeLabels": [], "DisplayOrder": order}
            for order, (_, ch) in enumerate(eeg_items)
        ],
    }
    avg_prof = {
        "Id": "trial-avg", "Name": "平均参考 (AVG)", "Revision": 1,
        "DeviceSignature": "template-layout",
        "ChannelConfigurationSnapshot": ch_cfg_obj,
        "AverageReferenceLabels": cortical_labels,
        "DerivedChannels": [
            {"Name": f"{ch}-AVG", "PositiveLabel": ch, "NegativeKind": 2, "NegativeLabels": cortical_labels, "DisplayOrder": order}
            for order, (_, ch) in enumerate(eeg_items)
        ],
    }
    return {
        "import_channel_configuration_snapshot_json": ch_cfg,
        "import_channel_column_mapping_json": col_map,
        "import_acquisition_montage_snapshot_json": json.dumps({"Id": "trial-ref"}),
        "import_montage_configuration_snapshot_json": json.dumps(ref_prof),
        "import_montage_catalogue_snapshot_json": json.dumps([ref_prof, avg_prof]),
    }


def _import_with_snapshots(recs: RecordingService, name: str, raw_bytes: bytes, labels: list[str], *,
                           verification_id: str | None = None):
    from app.models.recording import RecordingSummary
    from app.persistence import connect_database
    from app.persistence.repositories.recording import RecordingRepository

    rec = recs.create_imported_recording(name, ".edf", raw_bytes)
    snaps = _build_montage_snapshots(labels, tuple(rec.channel_types))
    recs._catalog.delete(rec.id)
    if verification_id is not None:
        snaps["id"] = verification_id
    updated = RecordingSummary(**{**rec.__dict__, **snaps})
    with connect_database(recs._catalog._database_path) as conn:
        RecordingRepository.insert_with_metadata(conn, updated)
    return recs.require_recording(updated.id)


def _decode_frame_scores(resp) -> list[np.ndarray]:
    import base64
    return [
        np.frombuffer(base64.b64decode(f.values_f32_b64), dtype="<f4")
        for f in resp.frames
        if f.available and f.values_f32_b64
    ]


def _run_perturbation_isolation_audit(
    edf_path: Path,
    sfreq: float,
    labels: list[str],
    asset_bundle: dict[str, object],
) -> dict[str, float]:
    """Inject +100uV, +5000uV spike, and NaN inside [18,22)s reject gap and verify 0.0 leakage."""
    fp1_idx = next(i for i, ch in enumerate(labels) if ch.upper() == "FP1")
    scale_to_uv = {"uv": 1.0, "µv": 1.0, "mv": 1e3, "v": 1e6}
    with pyedflib.EdfReader(str(edf_path)) as reader:
        n_total = min(int(round(32.0 * sfreq)), reader.getNSamples()[0])
        signals_uv = [
            reader.readSignal(index, start=0, n=n_total)
            * scale_to_uv[reader.getPhysicalDimension(index).strip().lower()]
            for index in range(len(labels))
        ]

    g_s = int(round(18.0 * sfreq))
    g_e = int(round(22.0 * sfreq))

    def _run_on_signals(sigs_uv: list[np.ndarray], *, inject_nan_in_gap: bool = False) -> np.ndarray:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            edf_tmp = tmp_dir / "pert.edf"
            with pyedflib.EdfWriter(str(edf_tmp), len(labels), file_type=pyedflib.FILETYPE_EDFPLUS) as w:
                for i, ch in enumerate(labels):
                    w.setSignalHeader(i, {
                        "label": ch, "dimension": "uV", "sample_frequency": int(round(sfreq)),
                        "physical_min": -20000.0, "physical_max": 20000.0,
                        "digital_min": -32768, "digital_max": 32767, "transducer": "", "prefilter": "",
                    })
                w.writeSamples(sigs_uv)
            recs = RecordingService(storage_dir=tmp_dir / "storage")
            prep = OfflineScientificPreprocessingService.for_recordings(recs)
            svc = SourceLocalizationService(recs, prep, asset_dir=ASSET_DIR)
            rec = _import_with_snapshots(recs, "pert.edf", edf_tmp.read_bytes(), labels)
            captured: list[np.ndarray] = []

            def _capture_solver(data_v, sfreq_hz, ch_names, **kw):
                captured.append(np.array(data_v, copy=True))
                return _solve_template_sloreta_unchecked(data_v, sfreq_hz, ch_names, fwd_bundle=asset_bundle)

            req = SourceLocalizationRequest(
                start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF",
                channel_names=[f"{ch}-REF" for ch in labels], max_time_points=12,
                preprocessing={
                    "artifact_rejection": {
                        "enabled": True, "policy": "reject",
                        "manual_segments": [{"start_sample": g_s, "end_sample": g_e}],
                    }
                },
            )
            if inject_nan_in_gap:
                from app.services.preprocessing import clean_segment_preparation

                prepare = clean_segment_preparation.prepare_clean_segments

                def with_nan(source, target, rate, names, *args, **kwargs):
                    contaminated = np.array(source, copy=True)
                    contaminated[g_s:g_e, names.index(f"{labels[fp1_idx]}-REF")] = np.nan
                    return prepare(contaminated, target, rate, names, *args, **kwargs)

                with patch.object(clean_segment_preparation, "prepare_clean_segments", with_nan):
                    svc.run_offline_trial_pipeline(rec.id, req, solver_fn=_capture_solver)
            else:
                svc.run_offline_trial_pipeline(rec.id, req, solver_fn=_capture_solver)
            return captured[0]

    base_mat = _run_on_signals(signals_uv)

    offset_sigs = [s.copy() for s in signals_uv]
    offset_sigs[fp1_idx][g_s:g_e] += 100.0
    offset_diff = float(np.max(np.abs(_run_on_signals(offset_sigs) - base_mat)))

    spike_sigs = [s.copy() for s in signals_uv]
    spike_sigs[fp1_idx][g_s + 10] += 5000.0
    spike_diff = float(np.max(np.abs(_run_on_signals(spike_sigs) - base_mat)))

    nan_diff = float(np.max(np.abs(_run_on_signals(signals_uv, inject_nan_in_gap=True) - base_mat)))
    return {"offset_100uV_diff": offset_diff, "spike_5000uV_diff": spike_diff, "nan_gap_diff": nan_diff}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 6 real-recording trial.")
    parser.add_argument("--edf", type=Path, default=DEFAULT_EDF)
    args = parser.parse_args()
    edf_path = args.edf.resolve()
    if not edf_path.is_file():
        raise FileNotFoundError(f"Real EDF not found: {edf_path}")

    hash_before = _sha256_file(edf_path)
    orig_sfreq, raw_labels, _ = _inspect_edf_metadata(edf_path)
    gate_status = inspect_offline_source_model_assets(ASSET_DIR)
    bundle_mb = sum(p.stat().st_size for p in ASSET_DIR.iterdir() if p.is_file()) / (1024.0 * 1024.0)

    rss_before, peak_before = _rss_mb()
    t0 = time.perf_counter()
    bundle = _build_template_forward_operator_unchecked(STANDARD_19_EEG_CHANNELS, ASSET_DIR, sfreq_hz=250.0)
    fwd_time_s = time.perf_counter() - t0
    rss_after_fwd, peak_after_fwd = _rss_mb()

    with tempfile.TemporaryDirectory() as tmp_dir:
        recs = RecordingService(storage_dir=Path(tmp_dir) / "storage")
        prep = OfflineScientificPreprocessingService.for_recordings(recs)
        svc = SourceLocalizationService(recs, prep, asset_dir=ASSET_DIR)
        rec = _import_with_snapshots(recs, edf_path.name, edf_path.read_bytes(), raw_labels)

        def _solver(data_v, sfreq_hz, ch_names, **kw):
            return _solve_template_sloreta_unchecked(data_v, sfreq_hz, ch_names, fwd_bundle=bundle, **kw)

        t_a = time.perf_counter()
        req_a = SourceLocalizationRequest(
            start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF",
            channel_names=[f"{ch}-REF" for ch in raw_labels], max_time_points=12,
        )
        res_a = svc.run_offline_trial_pipeline(rec.id, req_a, solver_fn=_solver)
        dt_a = time.perf_counter() - t_a

        t_b = time.perf_counter()
        req_b = SourceLocalizationRequest(
            start_s=10.0, end_s=30.0, montage_id="trial-avg", selected_reference="AVG",
            channel_names=[f"{ch}-AVG" for ch in raw_labels], max_time_points=12,
        )
        res_b = svc.run_offline_trial_pipeline(rec.id, req_b, solver_fn=_solver)
        dt_b = time.perf_counter() - t_b

        if [(f.actual_time_s, f.available) for f in res_a.frames] != [
            (f.actual_time_s, f.available) for f in res_b.frames
        ]:
            raise RuntimeError("REF/AVG frame timelines do not match.")
        scores_a = np.stack(_decode_frame_scores(res_a), axis=1)
        scores_b = np.stack(_decode_frame_scores(res_b), axis=1)
        ref_avg_max_diff = float(np.max(np.abs(scores_a - scores_b)))

        g_s = int(round(18.0 * orig_sfreq))
        g_e = int(round(22.0 * orig_sfreq))
        t_c = time.perf_counter()
        req_c = SourceLocalizationRequest(
            start_s=10.0, end_s=30.0, montage_id="trial-ref", selected_reference="REF",
            channel_names=[f"{ch}-REF" for ch in raw_labels], max_time_points=12,
            preprocessing={
                "artifact_rejection": {
                    "enabled": True, "policy": "reject",
                    "manual_segments": [{"start_sample": g_s, "end_sample": g_e}],
                }
            },
        )
        res_c = svc.run_offline_trial_pipeline(rec.id, req_c, solver_fn=_solver)
        dt_c = time.perf_counter() - t_c
        policy_results = []
        for base in (req_a, req_b):
            for policy in ("annotate", "reject"):
                if base is req_a and policy == "reject":
                    continue
                payload = base.model_dump()
                payload["preprocessing"] = req_c.preprocessing.model_dump()
                payload["preprocessing"]["artifact_rejection"]["policy"] = policy
                response = svc.run_offline_trial_pipeline(
                    rec.id, SourceLocalizationRequest.model_validate(payload), solver_fn=_solver
                )
                present = sum(frame.available for frame in response.frames)
                policy_results.append(f"- {base.selected_reference} / {policy}：{present}/{len(response.frames)} 帧，"
                                      f"标注覆盖 {response.provenance.annotated_artifact_ratio:.1%}。")

        req_w2 = SourceLocalizationRequest(
            start_s=30.0, end_s=50.0, montage_id="trial-ref", selected_reference="REF",
            channel_names=[f"{ch}-REF" for ch in raw_labels], max_time_points=12,
        )
        res_w2 = svc.run_offline_trial_pipeline(rec.id, req_w2, solver_fn=_solver)
        import base64
        sum_a = np.frombuffer(base64.b64decode(res_a.summary_values_f32_b64 or ""), dtype="<f4")
        sum_w2 = np.frombuffer(base64.b64decode(res_w2.summary_values_f32_b64 or ""), dtype="<f4")
        corr_w1_w2 = float(np.corrcoef(sum_a, sum_w2)[0, 1])

    pert_diffs = _run_perturbation_isolation_audit(
        edf_path, orig_sfreq, raw_labels, bundle
    )
    rss_end, peak_end = _rss_mb()

    hash_after = _sha256_file(edf_path)
    if hash_before != hash_after:
        raise RuntimeError("Source EDF hash mutated during read-only trial!")
    if ref_avg_max_diff > 1e-5:
        raise RuntimeError(f"Registered REF/AVG projection invariant violated: {ref_avg_max_diff:.3e}")
    if any(v > 0.0 for v in pert_diffs.values()):
        raise RuntimeError(f"Bad-segment perturbation leaked into retained frames: {pert_diffs}")

    avail_a = sum(1 for f in res_a.frames if f.available)
    avail_b = sum(1 for f in res_b.frames if f.available)
    avail_c = sum(1 for f in res_c.frames if f.available)
    eff_chs = res_a.provenance.effective_channels if res_a.provenance else []
    exc_chs = res_a.provenance.excluded_channels if res_a.provenance else []
    clean_pct_c = (res_c.provenance.clean_sample_ratio * 100.0) if res_c.provenance else 0.0

    lines = [
        "# 阶段 6 真实录音试运行与发布闭环核验（2026-12-15）", "",
        "## 1. 试运行条件与只读门禁核对",
        f"- **真实录音**：`{edf_path.name}`（{len(raw_labels)} 导，{orig_sfreq:.0f} Hz；选定 `10–30 s` 与 `30–50 s`）",
        f"- **源录音 SHA-256（前后一致）**：`{hash_before}`",
        f"- **生产门禁实测状态**：`available={gate_status['available']}`，`code={gate_status['code']}`（严格保持关闭；本试运行通过生产同一连续清洁段预处理/重采样/抽帧链路进行离线核验）",
        f"- **算法 / 模型**：`{SOURCE_LOCALIZATION_ALGORITHM_VERSION}` / `{SOURCE_MODEL_ID}` (`sLORETA, loose={DEFAULT_LOOSE}, depth={DEFAULT_DEPTH}, snr={DEFAULT_SNR}`)",
        f"- **保留皮层导联（{len(eff_chs)} 导）**：`{', '.join(eff_chs)}`",
        f"- **排除非皮层/未命名导联（{len(exc_chs)} 导）**：`{', '.join(exc_chs)}`",
        f"- **离线资产体积与 Win64 内存**：资产包 `{bundle_mb:.2f} MiB`（预算 `<= 270 MiB`）；正算子耗时 `{fwd_time_s:.2f} s`；工作集 `{rss_before:.1f} -> {rss_after_fwd:.1f} -> {rss_end:.1f} MiB`（峰值 `{peak_end:.1f} MiB`）",
        "", "## 2. 真实录音 REF/AVG、坏段隔离与扰动零泄漏核验（Task 6.1）",
        "| 场景 | 有效帧/总帧 | 清洁样本比例 | 峰值半球/顶点 | 峰值分数 | 距估计峰皮层扩散 (mm) | 耗时 (s) |",
        "|---|---:|---:|---|---:|---:|---:|",
        f"| A: 真实注册 REF 快照 (10–30s, none) | {avail_a}/{len(res_a.frames)} | {res_a.provenance.clean_sample_ratio:.1%} | {res_a.peak_hemi.upper()} #{res_a.peak_vertex_index} | {res_a.peak_value:.3f} | {res_a.spatial_dispersion_mm:.2f} | {dt_a:.3f} |",
        f"| B: 真实注册 AVG 快照 (10–30s, none) | {avail_b}/{len(res_b.frames)} | {res_b.provenance.clean_sample_ratio:.1%} | {res_b.peak_hemi.upper()} #{res_b.peak_vertex_index} | {res_b.peak_value:.3f} | {res_b.spatial_dispersion_mm:.2f} | {dt_b:.3f} |",
        f"| C: reject 坏段 (18–22s) | {avail_c}/12 | {clean_pct_c:.1f}% | {res_c.peak_hemi.upper()} #{res_c.peak_vertex_index} | {res_c.peak_value:.3f} | {res_c.spatial_dispersion_mm:.2f} | {dt_c:.3f} |",
        "",
        f"- **真实注册 REF/AVG 平均参考投影不变量误差（float32 往返）**：`{ref_avg_max_diff:.3e}`。",
        f"- **坏段扰动零泄漏实测（[18, 22) s 内注入）**：`+100 uV` 偏移最大差 `{pert_diffs['offset_100uV_diff']:.1e}`，`+5000 uV` 尖峰 `{pert_diffs['spike_5000uV_diff']:.1e}`，`NaN` 注入 `{pert_diffs['nan_gap_diff']:.1e}`（保留 {avail_c}/12 = {avail_c/12*100:.1f}% 帧，清洁样本 {clean_pct_c:.1f}%）。",
        *policy_results,
        "", "## 3. 相邻时间窗稳定性与生理解释边界（Task 6.2）",
        f"- 相邻时间窗 `10–30s` vs `30–50s` 平均皮层空间分布皮尔逊相关系数：`{corr_w1_w2:.4f}`。",
        "- **生理解释边界声明**：`标准模板估计，非个体 MRI 定位`。上述峰值与距估计峰皮层扩散仅反映 19 导联在 `fsaverage` 模板上的工程与数值稳定性，**绝不**将视觉或解剖“看起来合理”当作真实生理源真值。",
    ]
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Real trial complete: ref_avg_diff={ref_avg_max_diff:.3e}, pert={pert_diffs}, rss={rss_before:.1f}->{peak_end:.1f}MiB")


if __name__ == "__main__":
    main()
