"""Write machine-readable and OpenSpec-readable source-localization evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from app.scientific.primitives.source_forward_inverse import SOURCE_LOCALIZATION_ALGORITHM_VERSION
from app.scientific.primitives.source_localization_gate import inspect_offline_source_model_assets
from app.scientific.primitives.source_model_approval import (
    APPROVED_ASSET_SHA256,
    APPROVED_MNE_VERSION,
    APPROVED_SOURCE_ALGORITHM_VERSION,
    APPROVED_SOURCE_MODEL_ID,
    APPROVED_SOURCE_MODEL_VERSION,
    APPROVED_VALIDATION_REPORT_SHA256,
)
from app.scientific.primitives.source_model_bundle_check import sha256_file


def write_validation_reports(report: dict[str, Any], output_dir: Path) -> Path:
    """Generate candidate evidence without modifying the active bundle."""
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = output_dir / "validation_report.json"
    _replace_file(report_path, (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    _replace_file(output_dir / "validation-report.md", _render_markdown(report).encode("utf-8"))
    return report_path


def activate_validation_report(candidate_path: Path, asset_dir: Path, openspec_path: Path) -> None:
    """Activate exact reviewed bytes, then verify through the runtime gate."""
    candidate = candidate_path.read_bytes()
    digest = hashlib.sha256(candidate).hexdigest()
    if digest != APPROVED_VALIDATION_REPORT_SHA256:
        raise ValueError("Candidate report does not match the independently reviewed SHA-256 pin")
    report = json.loads(candidate)
    manifest_path = asset_dir / "manifest.json"
    report_path = asset_dir / "validation_report.json"
    previous_manifest = manifest_path.read_bytes()
    previous_report = report_path.read_bytes()
    manifest = json.loads(previous_manifest)
    if (
        report.get("algorithm_version") != SOURCE_LOCALIZATION_ALGORITHM_VERSION
        or report.get("algorithm_version") != APPROVED_SOURCE_ALGORITHM_VERSION
        or report.get("model_id") != manifest.get("model_id")
        or report.get("model_id") != APPROVED_SOURCE_MODEL_ID
        or manifest.get("model_version") != APPROVED_SOURCE_MODEL_VERSION
        or report.get("mne_version") != manifest.get("mne_version")
        or report.get("mne_version") != APPROVED_MNE_VERSION
        or report.get("overall_passed") is not True
    ):
        raise ValueError("Candidate scientific or model identity differs from the approved runtime")
    for name, expected in APPROVED_ASSET_SHA256.items():
        if manifest["sha256"].get(name) != expected or sha256_file(asset_dir / name) != expected:
            raise ValueError(f"Model asset differs from the approved bytes: {name}")

    markdown = _render_markdown(report).encode("utf-8")
    manifest["algorithm_version"] = report["algorithm_version"]
    manifest["sizes_bytes"][report_path.name] = len(candidate)
    manifest["scientific_validation"] = {
        "passed": True,
        "report_file": report_path.name,
        "report_sha256": digest,
    }
    try:
        _replace_file(report_path, candidate)
        _replace_file(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        status = inspect_offline_source_model_assets(asset_dir)
        if not status["available"]:
            raise RuntimeError(f"Source-model gate rejected candidate: {status['code']}: {status['message']}")
        _replace_file(openspec_path, markdown)
    except Exception:
        _replace_file(report_path, previous_report)
        _replace_file(manifest_path, previous_manifest)
        raise


def _replace_file(path: Path, content: bytes) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            temporary.replace(path)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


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
    status_label = "PASSED (仿真矩阵通过)" if report["overall_passed"] else "INCOMPLETE / FAILED (不得开放门禁)"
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
        "- 本地科研运行校验代码固定的报告摘要。随安装包分发另需资产再分发审核。",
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
