"""Write machine-readable and OpenSpec-readable source-localization evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from app.scientific.primitives.source_geometry import validate_source_model_geometry
from app.scientific.primitives.source_model_bundle_check import verify_bundle_structure_and_assets


def write_validation_reports(report: dict[str, Any], asset_dir: Path, openspec_path: Path) -> Path:
    """Persist one report and synchronize manifest sizes, geometry, and digest atomically."""
    manifest_path = asset_dir / "manifest.json"
    report_path = asset_dir / "validation_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sizes = dict(manifest.get("sizes_bytes") or {})
    sizes["validation_report.json"] = report_path.stat().st_size
    manifest["sizes_bytes"] = sizes
    manifest["geometry"] = validate_source_model_geometry(asset_dir)
    manifest["scientific_validation"] = {
        "passed": report["overall_passed"],
        "report_file": "validation_report.json",
        "report_sha256": _sha256(report_path),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    integrity_errors, _ = verify_bundle_structure_and_assets(
        asset_dir, require_release_approval=False, verify_geometry=False
    )
    if integrity_errors:
        raise RuntimeError(f"Manifest integrity check failed after writing report: {integrity_errors}")
    openspec_path.write_text(_render_markdown(report), encoding="utf-8")
    return report_path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _append_condition_table(lines: list[str], title: str, mapping: dict[str, dict[str, Any]]) -> None:
    lines.extend([
        "", f"## {title}",
        "| 条件 | 试验数 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) | 空间扩散 SD 中位数 (mm) | 失败率 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for name, res in mapping.items():
        n_trials = res.get("n_trials", res.get("n_dipoles", 0))
        lines.append(
            f"| {name} | {n_trials} | {res['hemisphere_accuracy']*100:.1f}% | {res['dle_median_mm']:.2f} | "
            f"{res['dle_p90_mm']:.2f} | {res['sd_median_mm']:.2f} | {res['failure_rate']*100:.1f}% |"
        )


def _render_markdown(report: dict[str, Any]) -> str:
    invariants = report["invariants"]
    provenance = report.get("validation_code_sha256", {})
    runtime = report.get("runtime_versions", {})
    status_label = "PASSED (仿真矩阵通过；仍待代码固定摘要与许可审核)" if report["overall_passed"] else "INCOMPLETE / FAILED (不得开放门禁)"
    lines = [
        "# 阶段 3 源定位独立仿真与几何门禁验证报告", "",
        f"- **总体结论**：`{status_label}`",
        f"- **算法 / 模型**：`{report['algorithm_version']}` / `{report['model_id']}` (MNE `{report['mne_version']}`)",
        f"- **冻结逆解**：`{report['frozen_params']['method']}` (`loose={report['frozen_params']['loose']}, depth={report['frozen_params']['depth']}, snr={report['frozen_params']['snr']}`)",
        f"- **验证代码基线**：`{report.get('source_revision', 'unavailable')}`（工作树修改：`{report.get('validation_code_dirty', True)}`）",
        f"- **运行时**：Python `{runtime.get('python', 'unknown')}` / NumPy `{runtime.get('numpy', 'unknown')}` / MNE `{runtime.get('mne', report['mne_version'])}`",
        "- **验证代码 SHA-256**：",
        *[f"  - `{name}`: `{digest}`" for name, digest in provenance.items()],
        "", "## 数学不变量",
        f"- 投影一致性误差：`{invariants['projection_consistency_err']:.3e}`",
        f"- 等价 REF/AVG 不变性误差：`{invariants['ref_avg_equivalence_err']:.3e}`",
        f"- 通道顺序置换不变性误差：`{invariants['permutation_invariance_err']:.3e}`",
        "", "## dSPM vs sLORETA 标定对照（名义浅层 SNR=5）",
        "| 方法配置 | 半球准确率 | DLE 中位数 (mm) | DLE P90 (mm) |", "|---|---:|---:|---:|",
    ]
    for name, result in report["method_comparison_snr5"].items():
        lines.append(f"| {name} | {result['hemisphere_accuracy']*100:.1f}% | {result['dle_median_mm']:.2f} | {result['dle_p90_mm']:.2f} |")
    lines.extend([
        "", "## 验证覆盖范围",
        f"- Profile：`{report['validation_profile']}`；随机种子数：`{report['seed_count']}`（`{report['seeds']}`）；独立源位置数：`{report['case_count']}`。",
        "- 解析球基准使用脑脊液、脑、颅骨和头皮四层；它与三层 BEM 是不同的独立正向模型。",
        "- **注意**：即使仿真矩阵全部通过，生产门禁仍受 `source_model_approval.py` 代码固定摘要与第三方数据再分发审核控制。",
    ])
    if "covariance_comparison_snr5" in report:
        _append_condition_table(lines, "噪声协方差策略对照（SNR=5）", report["covariance_comparison_snr5"])
    if "orientation_sweep_snr5" in report:
        _append_condition_table(lines, "源方向扫描（法向 / 45° 斜向 / 切向, SNR=5）", report["orientation_sweep_snr5"])
    if "bem_conductivity_sweep_snr5" in report:
        _append_condition_table(lines, "三层 BEM 颅骨电导率扰动（0.0042 / 0.0100 S/m, SNR=5）", report["bem_conductivity_sweep_snr5"])
    if "conductivity_sweep_snr5" in report:
        _append_condition_table(lines, "独立四层解析球颅骨电导率扫描（0.0042 / 0.0060 / 0.0100 S/m）", report["conductivity_sweep_snr5"])
    _append_condition_table(lines, "已知偶极子与独立解析球基准结果（冻结 sLORETA）", report["conditions"])
    lines.extend(["", "## 门槛逐项判定"])
    lines.extend(f"- `{name}`: `{'PASS' if passed else 'FAIL'}`" for name, passed in report["checks"].items())
    if report.get("coverage_gaps"):
        lines.extend(["", "## 尚未覆盖"])
        lines.extend(f"- {gap}" for gap in report["coverage_gaps"])
    return "\n".join(lines) + "\n"
